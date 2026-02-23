# Video Preview Alternatives: Detailed Comparison Charts

## Chart 1: Cost vs Time Trade-off

```
              TIME (Fastest to Slowest)
                     ←────────────────────→

COST    Browser-native (instant*) = ~$200
($)        *but 500% failure rate

 500        Cloud Service
            (2-4 hours)
            Cost: $80-240

 200        GPU Accel (1.8h)
            Cost: $200-2000 hardware

   0  ┌─────┬──────────┬──────────┬────────┐
      │  6h │   12h    │   18h    │   24h  │
      └─────┴──────────┴──────────┴────────┘

Batch FFmpeg      GPU Accel      Baseline
(14-24h)          (2-5h)         (already done)
Cost: $0          Cost: ~$300    Cost: $0
Effort: 4-8h      Effort: 2-4h   Effort: 0h
```

## Chart 2: Complexity vs Reliability

```
                                    ┌─────────────────────┐
                                    │  RELIABILITY        │
                                    │  ──────────────────│
                        ┌───────────┤  HIGH (✓✓)         │
                        │           │  MEDIUM (~)        │
                        │           │  LOW (✗)           │
                        │           └─────────────────────┘
                        │
   COMPLEXITY ↑         │
   (Effort)  │         │         Browser-Native
        20h  │         │         (10-15h dev, ~0% uptime)
             │         │         Nightmare
             │         │         ✗ ✗ ✗
             │         │
        15h  │         │         Docker Container
             │         │         (6-10h dev, ~98% uptime)
             │         │         Complex but stable
             │         │
        10h  │         │     Cloud Service         GPU Accel
             │         │     (13-21h dev)          (6-10h dev)
             │         │     Complex but proven    Complex
             │         │
         5h  │         │     Batch FFmpeg          PyAV
             │         │     (4-8h dev)            Library
             │         │     Straightforward       (12-16h dev)
             │         │     ~~~                   Over-engineered
             │         │
         0h  │─────────┴────────────────────────
             │    BASELINE               JPEG
             │    (0h dev)               (0h dev)
             │    Already done           Not viable
             │    ✓ ✓ ✓
             │
             0        5        10        15        20        25
                    COMPLEXITY (hours)
```

## Chart 3: Performance Scaling

```
Encoding Time for 3976 Videos

         Days
          │
      5   │ ■ Sequential CPU (baseline worst-case)
          │ ■ 4.8 days
      4   │
          │
      3   │                          ●
          │                        ● GPU (8 parallel)
      2   │                    ●   1.8-3 hours
          │               ●
      1   │          ●    Cloud
          │      ●        (2-4 hours)
          │  ●
      0   │___________●___________________
          │        1     2      4      8   16  ∞
                  Threads / Parallelism

    Baseline = Parallel 8-thread CPU: 14-24 hours
```

## Chart 4: Resource Usage Profile

```
CPU Load (% of system max)

Baseline (baseline = already done):
  ▁▁▁▁▁▁▁▁▁▁▁▁▁▁▁ 0% (no processing)

Batch FFmpeg (8 threads):
  ████████████████ 100% (maxed out)
  Duration: 14-24 hours continuous

GPU Acceleration (8 parallel jobs):
  CPU: ███░░░░░░░░░░░░░ 25% (I/O bound)
  GPU: ████████████████ 100%
  Duration: 2-5 hours

Cloud Service (submit all jobs):
  CPU: ░░░░░░░░░░░░░░░░ 0% (waiting on network)
  Network: ████████████░░░ 60%
  Duration: 2-4 hours


STORAGE USAGE

                        Baseline  Batch  GPU  Cloud
Input videos (clips/):   ~200 GB  ✓      ✓    Upload
Output (clip_images/):   ~40 GB   ✓      ✓    Download
Total disk needed:       240 GB   240    240  ~1 GB
```

## Chart 5: Setup Complexity (Implementation Steps)

```
BASELINE (0 steps - already done)
  ✓ Previews exist in lmedia/clip_images/

BATCH FFmpeg (5 steps)
  ✓ 1. Database query for clip list
  ✓ 2. FFmpeg wrapper script
  ✓ 3. Thread pool for parallelization
  ✓ 4. Error handling & retry
  ✓ 5. Progress tracking

GPU ACCELERATION (6 steps)
  ✓ 1. Detect GPU hardware
  ✓ 2. Install NVIDIA CUDA / Intel Media SDK
  ✓ 3. Compile FFmpeg with encoder support
  ✓ 4. Detect encoder in runtime
  ✓ 5. Fallback to CPU if unavailable
  ✓ 6. Performance tuning

CLOUD SERVICE (7 steps)
  ✓ 1. Create AWS account
  ✓ 2. Configure IAM roles & policies
  ✓ 3. Create S3 buckets
  ✓ 4. Create MediaConvert templates
  ✓ 5. Implement boto3 client
  ✓ 6. Add job submission logic
  ✓ 7. Implement async polling & retry

DOCKER (8 steps)
  ✓ 1. Create Dockerfile
  ✓ 2. Build Docker image
  ✓ 3. Create docker-compose.yml
  ✓ 4. Volume mount configuration
  ✓ 5. Resource limits setup
  ✓ 6. Health checks
  ✓ 7. Log aggregation
  ✓ 8. Cleanup scripts

BROWSER-NATIVE (9 steps - nightmare)
  ✓ 1. Embed video player
  ✓ 2. JavaScript injection in Playwright
  ✓ 3. MediaRecorder API setup
  ✓ 4. Canvas frame capture
  ✓ 5. Frame-to-codec pipeline
  ✓ 6. Memory management
  ✓ 7. Blob to File conversion
  ✓ 8. Form upload via Playwright
  ✓ 9. Error recovery (re-inject, retry, etc.)
```

## Chart 6: Failure Modes and Recovery

```
APPROACH          FAILURE MODE              RECOVERY DIFFICULTY

Baseline          File missing              Skip upload, manual upload later
                  Complexity: Low
                  Recovery: Quick (manual)

Batch FFmpeg      Out of disk space         Reduce thread count, clean temp
                  One file corrupt          Skip, continue with others
                  Complexity: Medium
                  Recovery: Resume from checkpoint

GPU Accel         GPU driver crash          Fallback to CPU, continue
                  VRAM exhaustion           Reduce batch size
                  Complexity: Medium
                  Recovery: Automatic fallback

Cloud Service     S3 upload fails           Retry with exponential backoff
                  Network timeout           Queue retry, continue
                  API quota exceeded        Wait 1 hour, resume
                  Cost overrun              Monitor budget, pause if needed
                  Complexity: High
                  Recovery: Complex polling + retry

Docker            Container crash           Restart container, resume
                  Volume unmounted          Check mounts, restart
                  Image corrupted           Rebuild image
                  Complexity: High
                  Recovery: Image rebuild takes time

Browser-native    Session crash             Entire preview lost, must restart
                  Memory exhaustion         Browser hangs, must kill & retry
                  Codec unavailable         Silent failure, undetectable error
                  Playwright disconnect    Entire batch fails
                  Complexity: Extreme
                  Recovery: Manual restart, risk of cascading failures
```

## Chart 7: Cost Analysis (3976 Videos)

```
CATEGORY          BASELINE    BATCH       GPU         CLOUD
              FFmpeg      FFmpeg+HW   MediaConvert

HARDWARE
CPU only:         $0          $0          $0          $0
GPU (optional):   $0          $0         $300-2K     $0
─────────────────────────────────────────────────────────

SOFTWARE
Development:      $0         400h @ $50  400h @ $50  600h @ $50
                            = $20k      = $20k      = $30k
(salary cost)

AWS/Cloud:        $0          $0          $0         $80
(processing)

Electricity:      $0         $300       $100        $0
(24h CPU)        (48W @ 14h) (GPU 200W @ 3h)

─────────────────────────────────────────────────────────
TOTAL:            $0         ~$20.3K    ~$20.4K    ~$30K
                  (already   (if paying (if paying (if paying
                   done)      for dev)   for dev)   for dev)

EFFECTIVE COST
(per video):      $0         $5.11      $5.13      $7.54
```

Note: Development cost is sunk regardless of approach.
Pure material cost:
- Baseline: $0
- Batch: $300 electricity
- GPU: $100 electricity + $300 hardware
- Cloud: $80 processing

## Chart 8: Decision Tree

```
                          START: Need previews?
                                  |
                    ┌─────────────┴──────────────┐
                    |                            |
                   NO                           YES
                    |                            |
              USE BASELINE                  Previews exist?
              (nothing needed)              |
              Cost: $0                      ├─ NO ──→ Generate them
              Effort: 0h                    │         |
              Risk: None                    │         └─ How soon?
              Status: Ready                 │
                                            ├─ YES ──→ USE BASELINE
                                            |         Cost: $0
                                                      Effort: 0h
                    ┌──────────────────────┐
                    |    FAST?             |
                    |    (within hours)    |
                    |                      |
          ┌─────────┼──────────┬───────────┘
          |         |          |
        Budget   Hardware   No Constraint
        YES?      YES?           |
         |         |            └→ Batch FFmpeg
         |         |              Cost: $0
         └→Cloud   └→GPU          Effort: 4-8h
           Service   Accel        Timeline: 14-24h
           Cost:     Cost:
           $80      ~$300
           Effort:  Effort:
           13-21h   6-10h
           Timeline: Timeline:
           2-4h     2-5h
```

## Chart 9: Timeline Comparison

```
                    Batch         GPU         Cloud
                    FFmpeg        Accel       Service
Development:        ████░░░░░░    ██░░░░░░░░  ████████░░
                    4-8 hours     6-10h       13-21h

Execution:          ██████████████ ░░░░░░░░░░  ████░░░░░░░
                    14-24 hours   2-5 hours   2-4 hours

Total Calendar:     ███████░░░░   ████░░░░░░  ███░░░░░░░
                    3-5 days      1-2 days    2-3 days
                    (real-world)  (if HW OK)   (if internet OK)

Risk of              LOW          MEDIUM      HIGH
interruption:
└─ CPU-bound        └─ Requires   └─ Internet
                      GPU OK          needed
```

## Chart 10: Use Case Matching

```
         I need:              Best Approach      Cost    Time
         ─────────────────────────────────────────────────────

         Fast preview gen    GPU Acceleration   $300    2-5h
         (time critical)     or Cloud           $80     2-4h

         Budget conscious    Batch FFmpeg       $0      14-24h

         No hardware         Cloud Service      $80     2-4h
         (storage limited)

         Maximum control     Batch FFmpeg       $0      14-24h
         (custom codecs)

         Extreme volume      Cloud Service      $400+   Parallel
         (>100k files)       with scaling

         Already done        BASELINE           $0      0h
         (previews exist)    (use as-is)

         Production ops      Docker +           $20k+   Complex
         (continuous)        Batch service

         Can't touch         Browser-native     $$       ✗
         server              (NOT recommended)   PAIN    Unreliable
```

## Chart 11: Quality Outcomes

```
VIDEO QUALITY (Subjective: worse ← → better)

JPEG Thumbnail    GIF             MP4 480p        MP4 720p        Full Video
(static)          (10 frames)     (preview)       (HD preview)    (original)
│                 │               │               │               │
└─────────────────┴───────────────┴───────────────┴───────────────┘
SKIP              NOT VIABLE      BASELINE        OPTIONAL        UPLOAD
ENTIRELY                                          UPGRADE

50% conversion    65% conversion  85% conversion  88% conversion  ~100%
expected          expected        expected        expected        (already seen)

File size:        File size:      File size:      File size:
~20KB             ~500KB-2MB      ~5-10MB         ~20-30MB
```

## Chart 12: Coupling & Dependency Risk

```
LOW COUPLING (✓ Good)
  ┌──────────────┐
  │ Baseline:    │
  │ Pre-existing │
  │ MP4 files    │
  │              │ → Just upload
  │ No deps      │   (simple)
  └──────────────┘

MEDIUM COUPLING
  ┌──────────────┐
  │ Batch FFmpeg │ → Requires FFmpeg binary
  │ (offline)    │   (but stable, portable)
  │              │
  └──────────────┘

HIGH COUPLING (✗ Risk)
  ┌──────────────────┐
  │ GPU Accel        │ → Requires specific GPU
  │                  │ → Requires CUDA/drivers
  │ (hardware-bound) │ → Version mismatch pain
  │                  │
  └──────────────────┘

VERY HIGH COUPLING (✗✗ Risk)
  ┌──────────────────────┐
  │ Cloud Service        │ → Requires AWS account
  │ (vendor lock-in)     │ → Requires internet
  │                      │ → Requires credentials
  │ (vendor-dependent)   │ → API changes break code
  │                      │ → Cost per API call
  │ (internet-dependent) │
  └──────────────────────┘

EXTREME COUPLING (✗✗✗ Risk)
  ┌──────────────────────────┐
  │ Browser-native           │ → Requires Playwright
  │ (fragile integration)    │ → Requires browser
  │                          │ → Requires JS injection
  │ (multiple points of      │ → Requires codec support
  │  failure)                │ → Bot detection evasion
  │                          │ → Session stability
  └──────────────────────────┘
```

---

## Summary Table: At a Glance

| Alternative | Cost | Dev Time | Run Time | Storage | Risk | Recommend |
|---|---|---|---|---|---|---|
| **Baseline** | $0 | 0h | 0min | 40GB | None | ✓ YES |
| **Batch FFmpeg** | $0 | 4-8h | 14-24h | 40GB | Low | ✓ If needed |
| **GPU Accel** | $300 | 6-10h | 2-5h | 40GB | Med | ~ Maybe |
| **Cloud Service** | $80 | 13-21h | 2-4h | <1GB | High | ~ Maybe |
| **GIF Format** | $0 | 2-3h | 5-10h | 10GB | Low | ~ Maybe |
| **PyAV Library** | $0 | 12-16h | 9-20h | 40GB | Med | ✗ No |
| **Docker** | $0 | 6-10h | 14-24h | 40GB+ | Med | ✗ No |
| **Browser-native** | $0 | 10-15h | <1h | 0GB | EXTREME | ✗✗ NO |
| **Server-side** | $0 | — | ? | 0GB | Unknown | ✗ No |
| **JPEG thumb** | $0 | 0h | 0min | 0GB | High | ✗ No |

---

## Key Takeaways

1. **Baseline is optimal** because previews already exist ($0, 0 effort)

2. **If generating needed**, Batch FFmpeg is best ($0, proven, 4-8h dev)

3. **GPU acceleration** only makes sense if hardware already owned

4. **Cloud services** introduce vendor lock-in and compliance concerns

5. **Browser-native** is architectural mismatch with Playwright

6. **Storage vs. Time** trade-off only matters with extreme constraints

7. **Quality vs. Cost** trade-off: GIF saves 50% storage, looks 20% worse

8. **Development cost** dominates (4-20h of engineering work)

9. **No single "best" solution** — depends on constraints

10. **Current situation** = best possible: previews exist, use them

