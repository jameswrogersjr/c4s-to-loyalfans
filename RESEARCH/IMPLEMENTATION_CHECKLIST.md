# Implementation Checklist: Adversarial Alternatives

For quick reference when deciding to implement any alternative approach.

---

## Current Status: BASELINE IN USE

### Checklist: Ready to Deploy
```
✓ Preview files exist in lmedia/clip_images/
✓ Supported formats: .mp4, .webm, .gif
✓ Upload code configured to find previews by filename
✓ Upload code silently skips if preview not found
✓ File structure matches expected pattern
✓ No additional dependencies required
```

**Action Required**: NONE - Use as-is

---

## IF: Previews Need To Be Generated

### Alternative 1: Batch FFmpeg Pre-Generation
**Status**: RECOMMENDED if previews don't exist

#### Development Checklist
```
□ 1. Database Setup
  □ Install/verify SQLite3
  □ Verify clips.db has 3976 records
  □ Test: SELECT COUNT(*) FROM clips;

□ 2. File Structure Validation
  □ Verify input directory: lmedia/clips/
  □ Check file count matches database
  □ Sample file exists and is readable
  □ Verify output directory exists: lmedia/clip_images/

□ 3. FFmpeg Installation
  □ Install FFmpeg (system package manager)
  □ Test: ffmpeg -version
  □ Verify codec support: ffmpeg -codecs | grep h264
  □ Verify encoder: ffmpeg -encoders | grep h264

□ 4. Python Script Development (4-8 hours)
  □ Create generate_previews.py
  □ Implement database query function
  □ Implement single-video preview function
  □ Test with 1 file (verify output)
  □ Implement thread pool (8 workers)
  □ Add error handling & logging
  □ Add progress tracking
  □ Add resume capability
  □ Test with 10 files
  □ Test with 100 files

□ 5. Testing
  □ Dry-run with --dry-run flag
  □ Inspect first 3 outputs manually
  □ Check file sizes (expected: 5-10MB each)
  □ Check duration (expected: 5-10 seconds)
  □ Spot-check video quality (open in player)
  □ Verify naming matches database filenames

□ 6. Validation
  □ Count output files: Should be ~3976
  □ Check disk space used: ~40GB expected
  □ Spot-check upload compatibility
  □ Test with upload_code.py on 3 files
```

#### Execution Checklist
```
□ 1. Pre-Flight Checks
  □ Backup database: cp clips.db clips.db.backup
  □ Verify free disk space: df -h (need >50GB)
  □ Close other applications (free RAM)
  □ Run on non-production machine if possible

□ 2. Start Processing
  □ Run: python generate_previews.py --workers 8
  □ Monitor: top / htop (verify 8 cores running)
  □ Monitor: df -h (watch disk space growth)
  □ Check logs: generate_previews.log

□ 3. During Execution (14-24 hours)
  □ Spot-check samples every hour
  □ Monitor for errors in log
  □ Restart if interrupted (resume from checkpoint)
  □ Allow to complete (DO NOT interrupt)

□ 4. Post-Completion
  □ Verify file count: ls lmedia/clip_images/ | wc -l
  □ Verify total size: du -sh lmedia/clip_images/
  □ Check for 0-byte files (corrupted): find lmedia/clip_images -size 0
  □ Delete any 0-byte files: find lmedia/clip_images -size 0 -delete
  □ Test 3 random uploads with upload_code.py
  □ Check upload_code.log for preview upload success
```

#### Roll-Back Checklist (If Needed)
```
□ 1. If Errors Found
  □ Delete corrupt output: rm -rf lmedia/clip_images/*
  □ Restore from backup: cp clips.db.backup clips.db (if needed)
  □ Review generate_previews.py logs
  □ Fix issue in script
  □ Restart: python generate_previews.py --resume

□ 2. If Interrupted
  □ Script should support --resume flag
  □ Check which file was last completed
  □ Restart from that point
  □ Monitor progress
```

---

## IF: Speed is Critical (< 6 hours)

### Alternative 2: GPU Acceleration
**Status**: CONDITIONAL on hardware availability

#### Pre-Flight Checklist
```
□ 1. Hardware Check
  □ Check GPU: nvidia-smi (for NVIDIA)
  □ Check VRAM: Expected >4GB
  □ Check driver version: nvidia-smi (expect 450+)
  □ Test GPU: nvidia-smi -pm 1

□ 2. Software Check
  □ Check CUDA installed: nvcc --version
  □ Check cuDNN installed: (nvidia library)
  □ Check FFmpeg with NVENC: ffmpeg -encoders | grep nvenc
  □ If NOT present, proceed to Installation
```

#### Installation Checklist (If Not Installed)
```
□ 1. Install NVIDIA CUDA Toolkit
  □ Download CUDA 12.x from nvidia.com
  □ Follow installation guide for your OS
  □ Verify: nvcc --version
  □ Add to PATH (if needed)

□ 2. Rebuild FFmpeg with NVENC Support
  □ git clone https://github.com/FFmpeg/FFmpeg.git
  □ cd FFmpeg
  □ ./configure --enable-nonfree --enable-cuda-nvcc --enable-cuvid --enable-nvenc
  □ make -j8
  □ sudo make install
  □ Verify: ffmpeg -encoders | grep nvenc

□ 3. Test GPU Encoding
  □ Test command: ffmpeg -i test.mp4 -c:v hevc_nvenc test_gpu.mp4
  □ Measure time (should be ~5-10 sec for 5min file)
  □ Compare to CPU (should be 10-100x faster)
```

#### Development Checklist (2-4 hours)
```
□ 1. Modify generate_previews.py
  □ Detect GPU availability: def has_gpu()
  □ Choose encoder: hevc_nvenc if available, else libx264
  □ Update FFmpeg command to use GPU encoder
  □ Test with 1 file on GPU
  □ Verify speed improvement (measure time)
  □ Add fallback to CPU if GPU fails

□ 2. Testing
  □ Test with 10 files on GPU
  □ Monitor GPU usage: nvidia-smi -l 1
  □ Check GPU memory (should stay <4GB)
  □ Spot-check output quality (should be identical)

□ 3. Validation
  □ Compare GPU vs CPU output (should be bit-identical or very close)
  □ Verify speed: expected 50-100x faster
  □ Spot-check file sizes (should be same)
```

#### Execution Checklist
```
□ 1. Run with GPU
  □ Run: python generate_previews.py --workers 8 --gpu
  □ Monitor GPU: nvidia-smi -l 1
  □ Monitor CPU: top (should be low)
  □ Timeline: 2-5 hours expected

□ 2. If GPU OOM (Out Of Memory)
  □ Reduce worker count: --workers 4
  □ Reduce batch size (if implemented)
  □ Restart and retry
```

---

## IF: Storage is Critical Constraint

### Alternative 3: GIF Format Instead of MP4
**Status**: CONDITIONAL on storage limitation

#### Analysis Checklist
```
□ 1. Current Space Usage
  □ Current: du -sh lmedia/clip_images/ (estimate 40GB)
  □ Available: df -h (how much free space)
  □ Decision: If <50GB available, consider GIF

□ 2. Quality Assessment
  □ Download sample MP4 preview
  □ Convert to GIF manually: ffmpeg -i sample.mp4 -vf scale=480:-1,fps=2 sample.gif
  □ Compare file sizes
  □ Visual comparison (acceptable quality?)
  □ If acceptable, proceed; if not, allocate more storage
```

#### Modification Checklist (2-3 hours)
```
□ 1. Update generate_previews.py
  □ Change output format from .mp4 to .gif
  □ Update FFmpeg encoder: -f gif (instead of -c:v libx264)
  □ Adjust FPS: fps=2 for animated GIF
  □ Test with 1 file

□ 2. Testing
  □ Test 10 files on GIF format
  □ Compare file sizes vs MP4 (expect 50-75% reduction)
  □ Visual inspection (animate GIF, check quality)
  □ Verify upload_code.py accepts .gif files (should, it does)

□ 3. Validation
  □ File size reduction acceptable?
  □ Visual quality acceptable?
  □ Proceed if both yes
```

#### Execution Checklist
```
□ 1. Generate GIF Previews
  □ Run with GIF output: python generate_previews.py --format gif --workers 8
  □ Timeline: 5-10 hours expected (faster than MP4)
  □ Check storage: du -sh lmedia/clip_images/ (expect 10GB)
  □ Spot-check 3 random files

□ 2. Validate with Upload
  □ Test upload_code.py with 3 files using GIF previews
  □ Check upload log: verify preview upload succeeded
  □ Test on live site if possible
```

---

## IF: Zero Local Compute Available

### Alternative 4: Cloud Service (AWS MediaConvert)
**Status**: CONDITIONAL on budget ($80-240)

#### Pre-Flight Checklist
```
□ 1. AWS Account Setup
  □ Create AWS account (free tier available)
  □ Verify billing info
  □ Create IAM user (NOT root)
  □ Create access key for user
  □ Store credentials securely

□ 2. S3 Bucket Setup
  □ Create S3 bucket for input videos: clips-input
  □ Create S3 bucket for output: clips-previews
  □ Enable versioning (optional)
  □ Set lifecycle policy (delete old versions)

□ 3. IAM Policy Setup
  □ Create policy for S3 access:
    - s3:ListBucket on input/output buckets
    - s3:GetObject on input bucket
    - s3:PutObject on output bucket
  □ Create policy for MediaConvert:
    - mediaconvert:CreateJob
    - mediaconvert:GetJob
    - mediaconvert:ListJobs
  □ Attach policies to user
```

#### Development Checklist (13-21 hours)
```
□ 1. Python Integration (using boto3)
  □ Install: pip install boto3
  □ Create MediaConvert job template
  □ Implement upload-to-S3 function
  □ Implement submit-job function
  □ Implement poll-for-completion
  □ Implement download-from-S3 function
  □ Test with 1 file end-to-end

□ 2. Error Handling
  □ Handle S3 upload errors
  □ Handle MediaConvert API errors
  □ Handle timeouts
  □ Add retry logic (exponential backoff)
  □ Add cost monitoring
  □ Test error scenarios

□ 3. Testing
  □ Test with 10 files
  □ Monitor costs (should be ~$0.03 per file)
  □ Check output quality
  □ Verify file naming
  □ Test with upload_code.py
```

#### Execution Checklist
```
□ 1. Pre-Flight
  □ Verify AWS credentials configured
  □ Check AWS account balance
  □ Verify S3 buckets accessible
  □ Test MediaConvert job submission with 1 file

□ 2. Run Batch Job
  □ Run: python upload_to_cloud.py --batch 3976
  □ Monitor: CloudWatch logs
  □ Monitor: S3 uploads/downloads
  □ Timeline: 2-4 hours (parallel processing)

□ 3. Download Results
  □ Script should download previews to lmedia/clip_images/
  □ Verify file count: ls lmedia/clip_images/ | wc -l
  □ Check total size
  □ Spot-check quality

□ 4. Final Check
  □ Test upload_code.py with 3 files
  □ Verify final cost in AWS billing
```

#### Cost Monitoring
```
□ 1. Estimate Costs
  □ MediaConvert: $0.004 per minute processed
  □ For 3976 videos × 5-10 min = ~$80-160
  □ S3 storage (temp): negligible (~$1)
  □ Data transfer: ~$0.02/GB = ~$0.40-0.80 per video

□ 2. Monitor During Execution
  □ Check AWS Cost Explorer hourly
  □ Set budget alert at $200
  □ Cancel if cost exceeds budget

□ 3. Review Final Cost
  □ Total should be $80-240
  □ If higher, investigate:
    - Are jobs timing out?
    - Are retries happening?
    - Check job logs
```

---

## VALIDATION: Confirm Everything Works

### Universal Validation Checklist
```
□ 1. File Discovery
  □ Run: ls -la lmedia/clip_images/ | head -20
  □ Verify files exist
  □ Check file sizes (not 0-byte)
  □ Spot-check 3 random files

□ 2. Format Validation
  □ Check file extensions: .mp4, .webm, .gif
  □ Verify extensions match database filenames
  □ Test with upload_code.py

□ 3. Quality Sampling
  □ Download 3 random files
  □ Play in media player
  □ Verify:
    - Video plays (not corrupted)
    - Duration ~5-10 seconds
    - Resolution looks acceptable
    - No obvious artifacts

□ 4. Upload Testing
  □ Modify upload_code.py: set LIMIT 3
  □ Run: python upload_code.py
  □ Check upload_code.log
  □ Verify preview upload completed
  □ Check upload_code.log: "Preview video upload completed successfully"

□ 5. Database Verification
  □ Verify clips.db not corrupted
  □ Test query: SELECT COUNT(*) FROM clips;
  □ Should show 3976

□ 6. Cleanup
  □ Remove LIMIT 3 from upload_code.py (if added for testing)
  □ Archive generation script
  □ Document parameters used (codec, bitrate, resolution)
  □ Delete .backup files (if no longer needed)
```

---

## Decision Tree: Which Alternative?

```
Do previews exist?
├─ YES
│  └─→ USE BASELINE (do nothing)
│
└─ NO
   ├─ How soon needed?
   │
   ├─ Hours (< 6h)
   │  ├─ GPU available?
   │  │  ├─ YES → Use GPU Acceleration
   │  │  └─ NO → Use Cloud Service ($80)
   │  │
   │  └─ Budget?
   │     ├─ YES → Cloud Service ($80-240)
   │     └─ NO → Can't meet deadline
   │
   ├─ Days (6-48h)
   │  ├─ Storage limited?
   │  │  ├─ YES → GIF Format (10GB, 5-10h)
   │  │  └─ NO → Batch FFmpeg (40GB, 14-24h)
   │  │
   │  └─ Quality critical?
   │     ├─ YES → Batch FFmpeg (full control)
   │     └─ NO → GIF Format (smaller, faster)
   │
   └─ Weeks (> 1 month)
      └─ Batch FFmpeg (best balance of cost/quality)
```

---

## Abort Criteria: When to Stop

```
DURING EXECUTION:
□ Disk space runs out → ABORT, add storage
□ Too many encoding errors (>5%) → STOP, investigate
□ Cost exceeding budget (cloud) → STOP, disable
□ System becomes unusable → STOP, restart machine

AFTER COMPLETION:
□ 0-byte files (corrupted) → RETRY
□ File count mismatch (< 3800 files) → INVESTIGATE
□ Quality issues (visual inspection) → RETRY with different params
□ Upload failures in test → INVESTIGATE encoding

IF ANY ABORT:
□ Review error logs
□ Fix root cause
□ Restart from checkpoint (if supported)
□ Or: Delete outputs and start over
```

---

## Document References

For detailed information, refer to:
- **ADVERSARIAL_ALTERNATIVES_ANALYSIS.md** - Full technical details
- **ADVERSARIAL_SUMMARY.md** - Executive summary
- **ALTERNATIVES_COMPARISON_CHARTS.md** - Visual comparisons
- **README_ADVERSARIAL_ANALYSIS.md** - Index and overview

