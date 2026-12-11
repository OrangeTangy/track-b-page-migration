/*
 * pagesim - trace-driven simulator for page migration between two memory tiers.
 *
 * A single application thread issues one memory access at a time (each access
 * stands for an LLC miss). Pages live either in fast, small local DRAM or in
 * slower, larger remote (CXL-like) memory. A migration policy decides when to
 * move pages between the tiers. Moving a page costs a fixed software overhead
 * (page-table update, TLB shootdown) paid by the application, plus a copy over
 * the remote link that competes with the application's own remote accesses.
 *
 * Usage: pagesim [--key value ...]   (see parse_args for the options)
 * Prints one JSON object with the configuration and the measured metrics.
 */
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* ------------------------------------------------------------------ configuration */

typedef struct {
    const char *workload;  /* stable | phase | uniform | scan */
    const char *policy;    /* none | oracle | window | ideal | touch | count | cost | rate */
    uint64_t seed;
    long accesses;
    long footprint_mib;
    double local_frac;     /* local capacity / footprint */
    long page_kib;         /* 4 or 2048 */
    double lat_local;      /* ns, loaded-free local DRAM latency */
    double lat_remote;     /* ns, remote-tier latency */
    double gap;            /* ns of compute between accesses */
    double link_gbs;       /* remote link bandwidth for demand traffic, GB/s = bytes/ns */
    double mig_gbs;        /* bandwidth available to migration copies, GB/s */
    double mig_overhead;   /* ns of software cost per migration, paid by the app */
    long epoch;            /* accesses between count decays */
    double threshold;      /* count policy: promote at this decayed count */
    double hysteresis;     /* cost policy: required benefit / cost ratio */
    double backlog_limit;  /* cost policy: skip promotions while this many ns of copies are queued */
    long phase_len;        /* phase workload: accesses per phase */
    double zipf;           /* skew of the hot-page distribution */
    double write_frac;
    long sample;           /* each access is seen by the policy with probability 1/sample */
    double horizon;        /* rate policy: accesses ahead that a page's current rate is assumed to last */
} Config;

static Config cfg = {
    "stable", "none", 1, 4000000, 256, 0.25, 4, 122.0, 250.0, 20.0,
    32.0, 8.0, 2000.0, 100000, 4.0, 1.5, 50000.0, 500000, 1.0, 0.3, 1, 100000.0,
};

static void usage_error(const char *msg)
{
    fprintf(stderr, "pagesim: %s\n", msg);
    exit(2);
}

static void parse_args(int argc, char **argv)
{
    for (int i = 1; i < argc; i += 2) {
        if (i + 1 >= argc)
            usage_error("every option needs a value");
        const char *k = argv[i] + 2, *v = argv[i + 1];
        if (strncmp(argv[i], "--", 2) != 0)
            usage_error("options start with --");
        if (!strcmp(k, "workload")) cfg.workload = v;
        else if (!strcmp(k, "policy")) cfg.policy = v;
        else if (!strcmp(k, "seed")) cfg.seed = strtoull(v, NULL, 10);
        else if (!strcmp(k, "accesses")) cfg.accesses = atol(v);
        else if (!strcmp(k, "footprint-mib")) cfg.footprint_mib = atol(v);
        else if (!strcmp(k, "local-frac")) cfg.local_frac = atof(v);
        else if (!strcmp(k, "page-kib")) cfg.page_kib = atol(v);
        else if (!strcmp(k, "lat-local")) cfg.lat_local = atof(v);
        else if (!strcmp(k, "lat-remote")) cfg.lat_remote = atof(v);
        else if (!strcmp(k, "gap")) cfg.gap = atof(v);
        else if (!strcmp(k, "link-gbs")) cfg.link_gbs = atof(v);
        else if (!strcmp(k, "mig-gbs")) cfg.mig_gbs = atof(v);
        else if (!strcmp(k, "mig-overhead")) cfg.mig_overhead = atof(v);
        else if (!strcmp(k, "epoch")) cfg.epoch = atol(v);
        else if (!strcmp(k, "threshold")) cfg.threshold = atof(v);
        else if (!strcmp(k, "hysteresis")) cfg.hysteresis = atof(v);
        else if (!strcmp(k, "backlog-limit")) cfg.backlog_limit = atof(v);
        else if (!strcmp(k, "phase-len")) cfg.phase_len = atol(v);
        else if (!strcmp(k, "zipf")) cfg.zipf = atof(v);
        else if (!strcmp(k, "write-frac")) cfg.write_frac = atof(v);
        else if (!strcmp(k, "sample")) cfg.sample = atol(v);
        else if (!strcmp(k, "horizon")) cfg.horizon = atof(v);
        else usage_error("unknown option");
    }
    if (cfg.accesses <= 0 || cfg.footprint_mib <= 0 || cfg.page_kib <= 0 || cfg.epoch <= 0 ||
        cfg.sample <= 0 || cfg.phase_len <= 0 || cfg.horizon <= 0)
        usage_error("sizes must be positive");
    if (cfg.local_frac < 0 || cfg.local_frac > 1)
        usage_error("local-frac must be in [0, 1]");
    const char *policies[] = { "none", "oracle", "window", "ideal", "touch", "count", "cost", "rate" };
    const char *workloads[] = { "stable", "phase", "uniform", "scan" };
    int known = 0;
    for (int i = 0; i < 8; i++) known |= !strcmp(cfg.policy, policies[i]);
    if (!known) usage_error("unknown policy");
    known = 0;
    for (int i = 0; i < 4; i++) known |= !strcmp(cfg.workload, workloads[i]);
    if (!known) usage_error("unknown workload");
}

/* ------------------------------------------------------------------ random numbers */

static uint64_t rng_state;

static uint64_t rng_next(void)  /* splitmix64 */
{
    uint64_t z = (rng_state += 0x9E3779B97F4A7C15ULL);
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ULL;
    z = (z ^ (z >> 27)) * 0x94D049BB133111EBULL;
    return z ^ (z >> 31);
}

static double rng_unit(void) { return (rng_next() >> 11) * (1.0 / 9007199254740992.0); }

static void shuffle(uint32_t *a, long n)
{
    for (long i = n - 1; i > 0; i--) {
        long j = (long)(rng_next() % (uint64_t)(i + 1));
        uint32_t t = a[i];
        a[i] = a[j];
        a[j] = t;
    }
}

/* ------------------------------------------------------------------ trace */

/*
 * Each trace entry is a 64-byte line index; bit 31 marks a write. Hotness is
 * assigned to 4 KiB base pages, scattered randomly through the footprint, so a
 * larger simulated page size groups hot and cold base pages together.
 */
#define WRITE_BIT 0x80000000u

static uint32_t *trace;

static void make_trace(void)
{
    long lines = cfg.footprint_mib * 1024L * 1024L / 64;
    long base_pages = lines / 64;
    trace = malloc(sizeof(uint32_t) * cfg.accesses);
    uint32_t *perm = malloc(sizeof(uint32_t) * base_pages);
    double *cdf = malloc(sizeof(double) * base_pages);
    if (!trace || !perm || !cdf)
        usage_error("out of memory");
    for (long i = 0; i < base_pages; i++)
        perm[i] = (uint32_t)i;
    shuffle(perm, base_pages);
    double total = 0;
    for (long r = 0; r < base_pages; r++) {
        total += 1.0 / pow((double)(r + 1), cfg.zipf);
        cdf[r] = total;
    }

    for (long i = 0; i < cfg.accesses; i++) {
        long line;
        if (!strcmp(cfg.workload, "scan")) {
            line = i % lines;
        } else {
            long base;
            if (!strcmp(cfg.workload, "uniform")) {
                base = (long)(rng_next() % (uint64_t)base_pages);
            } else {
                if (!strcmp(cfg.workload, "phase") && i > 0 && i % cfg.phase_len == 0)
                    shuffle(perm, base_pages);  /* a new set of pages becomes hot */
                double u = rng_unit() * total;
                long lo = 0, hi = base_pages - 1;
                while (lo < hi) {
                    long mid = (lo + hi) / 2;
                    if (cdf[mid] < u) lo = mid + 1;
                    else hi = mid;
                }
                base = perm[lo];
            }
            line = base * 64 + (long)(rng_next() % 64);
        }
        trace[i] = (uint32_t)line | (rng_unit() < cfg.write_frac ? WRITE_BIT : 0);
    }
    free(perm);
    free(cdf);
}

/* ------------------------------------------------------------------ simulator state */

enum { REMOTE = 0, LOCAL = 1, PROMOTING = 2 };

static long npages, capacity, occupancy;   /* occupancy counts LOCAL and PROMOTING pages */
static uint8_t *tier;
static double *count;                      /* decayed access count */
static int32_t *prev, *next;               /* LRU list of LOCAL pages; head = most recent */
static int32_t lru_head = -1, lru_tail = -1;

static void lru_remove(int32_t p)
{
    if (prev[p] >= 0) next[prev[p]] = next[p]; else lru_head = next[p];
    if (next[p] >= 0) prev[next[p]] = prev[p]; else lru_tail = prev[p];
    prev[p] = next[p] = -1;
}

static void lru_push_front(int32_t p)
{
    prev[p] = -1;
    next[p] = lru_head;
    if (lru_head >= 0) prev[lru_head] = p;
    lru_head = p;
    if (lru_tail < 0) lru_tail = p;
}

/* Migration copies queue on the link in FIFO order and drain whenever the link
   is not carrying demand traffic. Each queued copy completes once the total
   drained work passes its end offset. */
typedef struct {
    int32_t page;
    int promote;
    double end;
} Copy;

static Copy *queue;
static long q_head, q_tail, q_cap;
static double backlog, drained, last_drain, demand_busy;
static double now;

static long promotions, demotions, local_hits, remote_hits, writes;
static double overhead_time, demand_link_time;

#define HIST_NS 200000
static uint32_t *hist;
static long overflow;
static double lat_sum, lat_max;

static double copy_ns(void) { return cfg.page_kib * 1024.0 / cfg.mig_gbs; }
static double chunk_ns(void) { return 4096.0 / cfg.mig_gbs; }

static void drain_to(double t)
{
    double avail = (t - last_drain) - demand_busy;
    if (avail < 0)
        avail = 0;
    double work = avail < backlog ? avail : backlog;
    backlog -= work;
    drained += work;
    last_drain = t;
    demand_busy = 0;
    while (q_head < q_tail && queue[q_head % q_cap].end <= drained + 1e-9) {
        Copy c = queue[q_head % q_cap];
        q_head++;
        if (c.promote) {
            tier[c.page] = LOCAL;
            lru_push_front(c.page);
        }
    }
}

static void enqueue_copy(int32_t page, int promote)
{
    if (q_tail - q_head == q_cap)
        usage_error("migration queue overflow");
    backlog += copy_ns();
    Copy c = { page, promote, drained + backlog };
    queue[q_tail % q_cap] = c;
    q_tail++;
    now += cfg.mig_overhead;            /* page-table update / TLB shootdown on the app thread */
    overhead_time += cfg.mig_overhead;
    if (promote) promotions++;
    else demotions++;
}

/* Demote the least recently used local page to make room. */
static int make_room(void)
{
    if (occupancy < capacity)
        return 1;
    if (lru_tail < 0)
        return 0;                        /* everything local is still arriving */
    int32_t v = lru_tail;
    lru_remove(v);
    tier[v] = REMOTE;
    occupancy--;
    enqueue_copy(v, 0);
    return 1;
}

static void promote(int32_t p)
{
    if (!make_room())
        return;
    tier[p] = PROMOTING;
    occupancy++;
    enqueue_copy(p, 1);
}

/* ------------------------------------------------------------------ policies */

static int is(const char *name) { return !strcmp(cfg.policy, name); }

static double break_even_accesses(void)
{
    /* Accesses a page must receive before migrating it pays for itself (Thread 1-3-2, p. 4). */
    return (cfg.mig_overhead + copy_ns()) / (cfg.lat_remote - cfg.lat_local);
}

/* Rate estimate (rate policy): the access indices of each page's last RATE_K
   seen accesses, kept in a small ring. */
#define RATE_K 4
static uint32_t *stamps;   /* npages x RATE_K, access index + 1; 0 = empty */
static uint8_t *nstamps;

static void record_stamp(int32_t p, long i)
{
    uint8_t n = nstamps[p];
    stamps[(long)p * RATE_K + n % RATE_K] = (uint32_t)(i + 1);
    n++;
    if (n == 2 * RATE_K)
        n = RATE_K;            /* stays >= K once full; n % K is always the next slot */
    nstamps[p] = n;
}

/* Expected future accesses: the larger of the decayed count and the page's
   recent rate (from its K-th most recent seen access) times the horizon. */
static double predicted_uses(int32_t p, long i)
{
    double n = count[p];
    if (nstamps[p] >= RATE_K) {
        /* the slot about to be overwritten holds the oldest of the last K stamps */
        long oldest = (long)stamps[(long)p * RATE_K + nstamps[p] % RATE_K] - 1;
        double span = (double)(i - oldest);
        if (span < 1) span = 1;
        double by_rate = (RATE_K - 1) * (double)cfg.sample / span * cfg.horizon;
        if (by_rate > n) n = by_rate;
    }
    return n;
}

static void on_remote_access(int32_t p, long i)
{
    if (tier[p] != REMOTE)
        return;
    if (is("touch")) {
        promote(p);
    } else if (is("count")) {
        if (count[p] >= cfg.threshold)
            promote(p);
    } else if (is("cost")) {
        if (backlog > cfg.backlog_limit)
            return;                       /* the link is already busy with copies */
        double gain = cfg.lat_remote - cfg.lat_local;
        double cost = cfg.mig_overhead + copy_ns();
        double loss = 0;
        if (occupancy >= capacity) {
            if (lru_tail < 0)
                return;
            cost *= 2;                    /* the victim must be copied out too */
            loss = count[lru_tail] * gain;
        }
        if (count[p] * gain > cfg.hysteresis * (cost + loss))
            promote(p);
    } else if (is("rate")) {
        if (backlog > cfg.backlog_limit)
            return;
        double gain = cfg.lat_remote - cfg.lat_local;
        double cost = cfg.mig_overhead + copy_ns();
        double loss = 0;
        if (occupancy >= capacity) {
            if (lru_tail < 0)
                return;
            cost *= 2;
            loss = predicted_uses(lru_tail, i) * gain;
        }
        if (predicted_uses(p, i) * gain > cfg.hysteresis * (cost + loss))
            promote(p);
    }
}

/* ------------------------------------------------------------------ run */

static long *freq;

static int by_freq_desc(const void *a, const void *b)
{
    long fa = freq[*(const int32_t *)a], fb = freq[*(const int32_t *)b];
    if (fa != fb)
        return fa < fb ? 1 : -1;
    return *(const int32_t *)a - *(const int32_t *)b;   /* deterministic tie-break */
}

static int by_freq_asc(const void *a, const void *b) { return by_freq_desc(b, a); }

/* Per-phase oracle: at each window boundary, swap in the next window's hot
   remote pages for the coldest local pages when the known gain pays for both
   copies. The first window is placed for free, like the static oracle. */
static void window_oracle(long start, long lines_per_page, int32_t *in, int32_t *out)
{
    long end = start + cfg.phase_len;
    if (end > cfg.accesses) end = cfg.accesses;
    memset(freq, 0, sizeof(long) * npages);
    for (long i = start; i < end; i++)
        freq[(trace[i] & ~WRITE_BIT) / lines_per_page]++;
    if (start == 0) {
        for (long p = 0; p < npages; p++) in[p] = (int32_t)p;
        qsort(in, npages, sizeof(int32_t), by_freq_desc);
        for (long k = 0; k < capacity; k++) {
            tier[in[k]] = LOCAL;
            lru_push_front(in[k]);
        }
        occupancy = capacity;
        return;
    }
    long nin = 0, nout = 0;
    for (long p = 0; p < npages; p++) {
        if (tier[p] == REMOTE) in[nin++] = (int32_t)p;
        else if (tier[p] == LOCAL) out[nout++] = (int32_t)p;
    }
    qsort(in, nin, sizeof(int32_t), by_freq_desc);
    qsort(out, nout, sizeof(int32_t), by_freq_asc);
    double swap_cost = 2 * (cfg.mig_overhead + copy_ns());
    double gain = cfg.lat_remote - cfg.lat_local;
    for (long k = 0; k < nin; k++) {
        int fill = occupancy < capacity;
        if (!fill && k >= nout) break;
        long f_out = fill ? 0 : freq[out[k]];
        double cost = fill ? swap_cost / 2 : swap_cost;
        if ((double)(freq[in[k]] - f_out) * gain <= cost) break;
        if (!fill) {
            int32_t v = out[k];
            lru_remove(v);
            tier[v] = REMOTE;
            occupancy--;
            enqueue_copy(v, 0);
        }
        promote(in[k]);
    }
}

int main(int argc, char **argv)
{
    parse_args(argc, argv);
    rng_state = cfg.seed * 0x2545F4914F6CDD1DULL + 1;
    make_trace();

    long lines_per_page = cfg.page_kib * 1024 / 64;
    npages = cfg.footprint_mib * 1024L / cfg.page_kib;
    capacity = is("ideal") ? npages : (long)floor(cfg.local_frac * npages + 1e-9);
    tier = calloc(npages, 1);
    count = calloc(npages, sizeof(double));
    prev = malloc(sizeof(int32_t) * npages);
    next = malloc(sizeof(int32_t) * npages);
    q_cap = 2 * npages + 16;
    queue = malloc(sizeof(Copy) * q_cap);
    hist = calloc(HIST_NS + 1, sizeof(uint32_t));
    uint8_t *touched = calloc(npages, 1);
    if (!tier || !count || !prev || !next || !queue || !hist || !touched)
        usage_error("out of memory");
    for (long p = 0; p < npages; p++)
        prev[p] = next[p] = -1;
    if (is("rate")) {
        stamps = calloc((size_t)npages * RATE_K, sizeof(uint32_t));
        nstamps = calloc(npages, 1);
        if (!stamps || !nstamps)
            usage_error("out of memory");
    }
    int32_t *w_in = NULL, *w_out = NULL;
    if (is("window")) {
        freq = calloc(npages, sizeof(long));
        w_in = malloc(sizeof(int32_t) * npages);
        w_out = malloc(sizeof(int32_t) * npages);
        if (!freq || !w_in || !w_out)
            usage_error("out of memory");
    }

    if (is("oracle")) {
        /* Offline best static placement: the most-accessed pages of the whole trace. */
        freq = calloc(npages, sizeof(long));
        int32_t *order = malloc(sizeof(int32_t) * npages);
        for (long i = 0; i < cfg.accesses; i++)
            freq[(trace[i] & ~WRITE_BIT) / lines_per_page]++;
        for (long p = 0; p < npages; p++)
            order[p] = (int32_t)p;
        qsort(order, npages, sizeof(int32_t), by_freq_desc);
        for (long k = 0; k < capacity; k++) {
            tier[order[k]] = LOCAL;
            lru_push_front(order[k]);
        }
        occupancy = capacity;
        free(freq);
        free(order);
    }

    for (long i = 0; i < cfg.accesses; i++) {
        uint32_t e = trace[i];
        int32_t p = (int32_t)((e & ~WRITE_BIT) / lines_per_page);
        if (e & WRITE_BIT)
            writes++;
        if (i > 0 && i % cfg.epoch == 0)
            for (long q = 0; q < npages; q++)
                count[q] *= 0.5;
        /* The policy sees one access in `sample`; a seen access counts for `sample`. */
        int seen = cfg.sample == 1 || rng_next() % (uint64_t)cfg.sample == 0;
        if (seen) {
            count[p] += (double)cfg.sample;
            if (stamps) record_stamp(p, i);
        }

        now += cfg.gap;
        drain_to(now);
        double start = now;
        if (w_in && i % cfg.phase_len == 0)
            window_oracle(i, lines_per_page, w_in, w_out);   /* migration overhead lands on this access */

        /* First touch places a page locally while there is room (all policies except oracle). */
        if (!touched[p]) {
            touched[p] = 1;
            if (!is("oracle") && !is("window") && tier[p] == REMOTE && occupancy < capacity) {
                tier[p] = LOCAL;
                occupancy++;
                lru_push_front(p);
            }
        }

        double lat;
        if (tier[p] == LOCAL) {
            lat = cfg.lat_local;
            local_hits++;
            lru_remove(p);
            lru_push_front(p);
        } else {
            /* A demand request waits for the copy chunk currently on the link. */
            double wait = 0;
            if (backlog > 0) {
                wait = chunk_ns() - fmod(drained, chunk_ns());
                if (wait > backlog) wait = backlog;
            }
            double occ = 64.0 / cfg.link_gbs;
            lat = cfg.lat_remote + wait + occ;
            demand_busy += occ;
            demand_link_time += occ;
            remote_hits++;
        }
        now += lat;
        if ((tier[p] == REMOTE || tier[p] == PROMOTING) && (seen || is("touch")))
            on_remote_access(p, i);
        lat = now - start;                 /* includes any migration overhead this access triggered */

        lat_sum += lat;
        if (lat > lat_max) lat_max = lat;
        long b = (long)lat;
        if (b > HIST_NS) overflow++;
        else hist[b]++;
    }

    /* ---- invariants: the run is rejected if any of these fail ---- */
    long local_now = 0, promoting_now = 0, lru_len = 0;
    for (long p = 0; p < npages; p++) {
        if (tier[p] == LOCAL) local_now++;
        if (tier[p] == PROMOTING) promoting_now++;
    }
    for (int32_t p = lru_head; p >= 0; p = next[p]) lru_len++;
    int ok = (local_hits + remote_hits == cfg.accesses) && (occupancy <= capacity) &&
             (local_now + promoting_now == occupancy) && (lru_len == local_now);
    if (!ok) {
        fprintf(stderr, "pagesim: invariant failed\n");
        return 3;
    }

    double pct[4] = { 0.50, 0.95, 0.99, 0.999 }, val[4] = { 0 };
    for (int k = 0; k < 4; k++) {
        long need = (long)ceil(pct[k] * cfg.accesses), seen = 0;
        val[k] = HIST_NS + 1;
        for (long b = 0; b <= HIST_NS; b++) {
            seen += hist[b];
            if (seen >= need) { val[k] = (double)b; break; }
        }
    }
    double copy_time = (promotions + demotions) * copy_ns();
    printf("{\"workload\":\"%s\",\"policy\":\"%s\",\"seed\":%llu,\"accesses\":%ld,"
           "\"footprint_mib\":%ld,\"local_frac\":%g,\"page_kib\":%ld,\"lat_local\":%g,\"lat_remote\":%g,"
           "\"gap\":%g,\"link_gbs\":%g,\"mig_gbs\":%g,\"mig_overhead\":%g,\"epoch\":%ld,\"threshold\":%g,"
           "\"hysteresis\":%g,\"backlog_limit\":%g,\"phase_len\":%ld,\"zipf\":%g,\"write_frac\":%g,\"sample\":%ld,\"horizon\":%g,",
           cfg.workload, cfg.policy, (unsigned long long)cfg.seed, cfg.accesses, cfg.footprint_mib,
           cfg.local_frac, cfg.page_kib, cfg.lat_local, cfg.lat_remote, cfg.gap, cfg.link_gbs, cfg.mig_gbs,
           cfg.mig_overhead, cfg.epoch, cfg.threshold, cfg.hysteresis, cfg.backlog_limit, cfg.phase_len,
           cfg.zipf, cfg.write_frac, cfg.sample, cfg.horizon);
    printf("\"pages\":%ld,\"capacity\":%ld,\"time_ns\":%.3f,\"throughput_macc_s\":%.4f,"
           "\"local_fraction\":%.6f,\"local_hits\":%ld,\"remote_hits\":%ld,\"writes\":%ld,"
           "\"promotions\":%ld,\"demotions\":%ld,\"migration_bytes\":%.0f,\"overhead_ns\":%.1f,"
           "\"link_util\":%.6f,\"mean_ns\":%.6f,\"p50_ns\":%.0f,\"p95_ns\":%.0f,\"p99_ns\":%.0f,\"p999_ns\":%.0f,"
           "\"max_ns\":%.1f,\"overflow\":%ld,\"break_even_accesses\":%.2f,\"backlog_end_ns\":%.1f}\n",
           npages, capacity, now, cfg.accesses / now * 1e3, (double)local_hits / cfg.accesses, local_hits,
           remote_hits, writes, promotions, demotions, (double)(promotions + demotions) * cfg.page_kib * 1024.0,
           overhead_time, (copy_time - backlog + demand_link_time) / now, lat_sum / cfg.accesses, val[0],
           val[1], val[2], val[3], lat_max, overflow, break_even_accesses(), backlog);
    return 0;
}
