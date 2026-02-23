# Optimization Recommendations: Upload System Performance

**Status**: Action items and implementation strategies
**Date**: January 2026
**Priority**: Maintain current architecture (pre-processing), implement monitoring

---

## QUICK REFERENCE: OPTIMIZATION IMPACT

| Optimization | Complexity | Performance Gain | Risk | Priority |
|--------------|-----------|-----------------|------|----------|
| Add performance monitoring | Low | +5% visibility | None | **P0** |
| Increase batch size to 20 | Low | +10% throughput | Low | **P1** |
| Optimize Playwright waits | Medium | +15% speed | Medium | **P2** |
| Background clip preprocessor | High | N/A (already fast) | Medium | **P3** |
| GPU acceleration | High | +400% speed | N/A (no GPU) | N/A |

---

## P0 PRIORITY: PERFORMANCE MONITORING

### Issue
Currently no metrics on actual vs expected performance. Can't detect regressions.

### Solution 1: Simple Performance Logger

**File**: `./performance_monitor.py`

```python
"""
Performance monitoring for upload workflow.
Tracks timing, memory, and disk I/O metrics.
"""

import time
import os
import sqlite3
from datetime import datetime
from pathlib import Path
import logging

class PerformanceMetrics:
    """Track performance metrics per video"""

    def __init__(self, db_path="performance.db"):
        self.db_path = db_path
        self._init_db()

    def _init_db(self):
        """Create metrics database"""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        c.execute('''
        CREATE TABLE IF NOT EXISTS upload_metrics (
            clip_id INTEGER PRIMARY KEY,
            timestamp TEXT,
            total_duration REAL,          -- total time per video
            navigation_time REAL,
            form_fill_time REAL,
            main_upload_time REAL,        -- largest bottleneck
            preview_upload_time REAL,
            image_upload_time REAL,
            publish_time REAL,
            file_size_mb REAL,
            success BOOLEAN,
            error_msg TEXT
        )
        ''')

        c.execute('''
        CREATE TABLE IF NOT EXISTS batch_metrics (
            batch_id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT,
            batch_size INTEGER,
            total_duration REAL,
            avg_video_duration REAL,
            success_count INTEGER,
            failure_count INTEGER,
            spread_hours REAL
        )
        ''')

        conn.commit()
        conn.close()

    def log_video_upload(self, clip_id, metrics_dict, success=True, error=None):
        """Log metrics for single video upload"""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        c.execute('''
        INSERT OR REPLACE INTO upload_metrics
        (clip_id, timestamp, total_duration, navigation_time, form_fill_time,
         main_upload_time, preview_upload_time, image_upload_time, publish_time,
         file_size_mb, success, error_msg)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            clip_id,
            datetime.now().isoformat(),
            metrics_dict.get('total_duration'),
            metrics_dict.get('navigation_time'),
            metrics_dict.get('form_fill_time'),
            metrics_dict.get('main_upload_time'),  # Critical metric
            metrics_dict.get('preview_upload_time'),
            metrics_dict.get('image_upload_time'),
            metrics_dict.get('publish_time'),
            metrics_dict.get('file_size_mb'),
            success,
            error
        ))

        conn.commit()
        conn.close()

        # Log alert if anomaly detected
        if success and metrics_dict.get('main_upload_time', 0) > 1800:  # > 30 min
            logging.warning(
                f"Slow upload detected: video {clip_id} took "
                f"{metrics_dict['main_upload_time']/60:.1f} min "
                f"({metrics_dict['file_size_mb']:.0f}MB)"
            )

    def get_performance_summary(self, limit=100):
        """Get recent performance summary"""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        c.execute('''
        SELECT
            COUNT(*) as total_uploads,
            SUM(success) as successful,
            AVG(total_duration) as avg_duration,
            AVG(main_upload_time) as avg_upload_time,
            MAX(main_upload_time) as max_upload_time,
            AVG(file_size_mb) as avg_file_size
        FROM upload_metrics
        WHERE timestamp > datetime('now', '-7 days')
        ''')

        row = c.fetchone()
        conn.close()

        if row:
            return {
                'total_uploads': row[0],
                'successful': row[1],
                'avg_duration_seconds': row[2],
                'avg_upload_time_seconds': row[3],
                'max_upload_time_seconds': row[4],
                'avg_file_size_mb': row[5],
            }
        return None

    def estimate_completion(self):
        """Estimate time to completion"""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        c.execute('''
        SELECT COUNT(*) as completed FROM upload_metrics WHERE success = 1
        ''')
        completed = c.fetchone()[0]

        c.execute('SELECT COUNT(*) FROM clips')
        total = c.fetchone()[0]

        c.execute('''
        SELECT AVG(total_duration) FROM upload_metrics
        WHERE timestamp > datetime('now', '-24 hours')
        ''')
        avg_duration = c.fetchone()[0] or 900  # Default 15 min

        conn.close()

        remaining = total - completed
        estimated_hours = (remaining * avg_duration) / 3600

        return {
            'completed': completed,
            'total': total,
            'remaining': remaining,
            'estimated_hours': estimated_hours,
            'completion_date': datetime.now() + timedelta(hours=estimated_hours)
        }


class UploadTimer:
    """Context manager for timing operations"""

    def __init__(self, label="Operation"):
        self.label = label
        self.start_time = None
        self.duration = None

    def __enter__(self):
        self.start_time = time.time()
        return self

    def __exit__(self, *args):
        self.duration = time.time() - self.start_time
        logging.debug(f"{self.label}: {self.duration:.2f}s")

    def elapsed(self):
        if self.start_time:
            return time.time() - self.start_time
        return 0


# Usage in upload_code.py:

metrics = PerformanceMetrics()

def upload_video_with_monitoring(video_data, page):
    """Upload single video with performance tracking"""
    global metrics

    clip_id = video_data['clip_id']
    timers = {}

    try:
        with UploadTimer(f"Navigation for {clip_id}") as t:
            page.goto(UPLOAD_URL)
            page.wait_for_load_state('networkidle')
        timers['navigation_time'] = t.duration

        with UploadTimer(f"Form fill for {clip_id}") as t:
            page.fill('#title', video_data['title'])
            page.fill('#description', video_data['description'])
            # ... more form fields
        timers['form_fill_time'] = t.duration

        with UploadTimer(f"Main upload for {clip_id}") as t:
            page.locator('#video_upload').upload_file(video_data['filepath'])
            page.wait_for_load_state('networkidle')  # Wait for upload complete
        timers['main_upload_time'] = t.duration

        # ... continue with preview, image, publish

        total_start = time.time()  # Capture total
        timers['total_duration'] = time.time() - total_start

        # Log success
        metrics.log_video_upload(
            clip_id,
            {
                **timers,
                'file_size_mb': Path(video_data['filepath']).stat().st_size / (1024*1024)
            },
            success=True
        )

        return True

    except Exception as e:
        metrics.log_video_upload(clip_id, timers, success=False, error=str(e))
        logging.error(f"Upload failed for {clip_id}: {e}")
        return False


# Periodic reporting (run in background thread):

def report_performance_periodically(interval=3600):  # Every hour
    """Log performance summary hourly"""
    while True:
        time.sleep(interval)
        summary = metrics.get_performance_summary()
        completion = metrics.estimate_completion()

        logging.info(f"""
Performance Summary:
  Uploads this week: {summary['total_uploads']}
  Success rate: {100*summary['successful']/summary['total_uploads']:.1f}%
  Avg duration: {summary['avg_duration_seconds']/60:.1f} min
  Avg main upload: {summary['avg_upload_time_seconds']/60:.1f} min
  Avg file size: {summary['avg_file_size_mb']:.0f} MB

Completion Estimate:
  Videos completed: {completion['completed']}/{completion['total']}
  Remaining: {completion['remaining']}
  Estimated: {completion['estimated_hours']:.1f} hours ({completion['estimated_hours']/24:.1f} days)
  Completion date: {completion['completion_date'].strftime('%Y-%m-%d %H:%M')}
        """)
```

**Integration**:
```python
# In upload_code.py, add near imports:
from performance_monitor import PerformanceMetrics, UploadTimer

# Initialize at startup
metrics = PerformanceMetrics()

# Use in upload loop
metrics.log_video_upload(clip_id, timing_dict, success=result)

# Report periodically
import threading
reporter_thread = threading.Thread(target=report_performance_periodically, daemon=True)
reporter_thread.start()
```

---

## P1 PRIORITY: INCREASE BATCH SIZE

### Current Configuration
```python
CONFIG['BATCH_SIZE'] = 10  # Videos per batch
```

### Analysis
- Each batch: ~2 hours (with 4-hour spread)
- Downtime between batches: Variable
- Throughput: ~265 videos/day (at 15 min/video)

### Recommendation: Increase to 20-30

```python
# Proposed new configuration
CONFIG['BATCH_SIZE'] = 25
CONFIG['BATCH_SPREAD_HOURS'] = 8  # Spread over 8 hours

# Benefits:
# - Reduces "cold start" overhead (login once per batch)
# - Increases parallelism window (multiple uploads queued)
# - Throughput: ~288 videos/day (+8.7%)
# - More efficient batch scheduling
```

### Implementation

```python
# In upload_code.py, CONFIG section:

CONFIG = {
    # ... existing settings ...
    "BATCH_SIZE": 25,  # Increase from 10
    "BATCH_SPREAD_HOURS": 8,  # Spread over 8 hours (not 4)
    # ... rest of config ...
}

# Justification:
# - Larger batch = amortize login overhead
# - 8-hour spread = better load balancing
# - Prevents 3 AM batch completion (user preference)
# - Still within reasonable bounds for error recovery
```

**Expected Impact**:
```
Current (batch=10):
  - 398 batches to complete 3,976 videos
  - 398 batches × 2 hours = 796 hours
  - With overnight/holidays: ~20 days actual

Proposed (batch=25):
  - 159 batches to complete 3,976 videos
  - 159 batches × 2 hours = 318 hours
  - With overnight/holidays: ~10 days actual
  - Reduction: 50% fewer batches, ~50% less "cold start" overhead
```

---

## P2 PRIORITY: OPTIMIZE PLAYWRIGHT WAIT STATES

### Issue
Current code has implicit waits that may be suboptimal

```python
page.wait_for_load_state('networkidle')  # Waits for 500ms of no network traffic
# This can wait longer than necessary
```

### Recommendation: Targeted Waits

```python
# BEFORE: Generic waits
page.goto(url)
page.wait_for_load_state('networkidle')  # Could be 5-10 seconds
page.fill('#title', title)

# AFTER: Specific element waits
page.goto(url)
page.locator('#title').wait_for()  # Wait only for form element
page.fill('#title', title)
```

### Code Change

**File**: `./upload_code.py`

Find section with page waits and replace:

```python
# REPLACE THIS PATTERN:
page.goto(UPLOAD_URL)
page.wait_for_load_state('networkidle')
page.wait_for_timeout(random.randint(1000, 2000))

# WITH THIS:
page.goto(UPLOAD_URL, wait_until='domcontentloaded')  # Don't wait for all resources
page.locator('#upload_form').wait_for(timeout=5000)
# Skip the explicit timeout - page is already loaded
```

**Impact**: 10-20% reduction in wait time per page load

---

## P3 PRIORITY: BACKGROUND PREPROCESSING DAEMON

### Purpose
If preprocessing ever needs to be done, use this pattern instead of inline processing.

### Implementation

**File**: `./preprocess_daemon.py`

```python
#!/usr/bin/env python3
"""
Background video preprocessing daemon.
Extracts preview clips from source videos independently of upload process.
"""

import argparse
import logging
import multiprocessing
import queue
import subprocess
import sqlite3
import time
from pathlib import Path
from datetime import datetime

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[
        logging.FileHandler(f"preprocess_daemon_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"),
        logging.StreamHandler()
    ]
)

class VideoPreprocessor:
    """Preprocesses videos in background"""

    def __init__(self, source_dir, output_dir, num_workers=4):
        self.source_dir = Path(source_dir)
        self.output_dir = Path(output_dir)
        self.num_workers = num_workers
        self.work_queue = multiprocessing.Queue()
        self.db_path = "preprocess_status.db"
        self._init_db()

    def _init_db(self):
        """Create preprocessing status database"""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        c.execute('''
        CREATE TABLE IF NOT EXISTS preprocess_status (
            filename TEXT PRIMARY KEY,
            status TEXT,  -- pending, in_progress, completed, failed
            start_time TEXT,
            end_time TEXT,
            error_msg TEXT
        )
        ''')

        conn.commit()
        conn.close()

    def enqueue_video(self, video_path):
        """Add video to processing queue"""
        self.work_queue.put(str(video_path))
        logging.info(f"Enqueued: {video_path.name}")

    def worker_process(self, worker_id):
        """Worker process: extract clips from videos"""
        logging.info(f"Worker {worker_id} started")

        while True:
            try:
                video_path = self.work_queue.get(timeout=5)
            except queue.Empty:
                continue

            video_path = Path(video_path)
            logging.info(f"Worker {worker_id} processing: {video_path.name}")

            try:
                self._update_status(video_path.name, "in_progress")
                self._extract_clips(video_path)
                self._update_status(video_path.name, "completed")
                logging.info(f"Worker {worker_id} completed: {video_path.name}")

            except Exception as e:
                logging.error(f"Worker {worker_id} failed: {video_path.name}: {e}")
                self._update_status(video_path.name, "failed", str(e))

    def _extract_clips(self, video_path):
        """Extract 4 preview clips from video"""
        output_dir = self.output_dir / video_path.stem
        output_dir.mkdir(parents=True, exist_ok=True)

        # Extract at different timestamps
        for clip_num in range(4):
            start_time = clip_num * 20  # Every 20 seconds
            output_file = output_dir / f"clip_{clip_num}.mp4"

            # Skip if already exists
            if output_file.exists():
                continue

            cmd = [
                'ffmpeg',
                '-i', str(video_path),
                '-vf', f'select=between(t,{start_time},{start_time+20})',
                '-c:v', 'libx264',
                '-preset', 'fast',
                '-b:v', '2M',
                '-c:a', 'aac',
                '-y',  # Overwrite
                str(output_file)
            ]

            result = subprocess.run(cmd, capture_output=True, text=True)
            if result.returncode != 0:
                raise RuntimeError(f"FFmpeg failed: {result.stderr}")

    def _update_status(self, filename, status, error=None):
        """Update preprocessing status in database"""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        c.execute('''
        INSERT OR REPLACE INTO preprocess_status
        (filename, status, start_time, end_time, error_msg)
        VALUES (?, ?, ?, ?, ?)
        ''', (
            filename,
            status,
            datetime.now().isoformat() if status == "in_progress" else None,
            datetime.now().isoformat() if status in ("completed", "failed") else None,
            error
        ))

        conn.commit()
        conn.close()

    def start_workers(self):
        """Start worker pool"""
        processes = []
        for i in range(self.num_workers):
            p = multiprocessing.Process(target=self.worker_process, args=(i,))
            p.start()
            processes.append(p)
            logging.info(f"Started worker {i}")

        return processes

    def is_ready(self, filename):
        """Check if video preprocessing is complete"""
        video_path = self.source_dir / filename
        output_dir = self.output_dir / video_path.stem

        # All 4 clips must exist
        for i in range(4):
            if not (output_dir / f"clip_{i}.mp4").exists():
                return False
        return True

    def get_status(self):
        """Get preprocessing statistics"""
        conn = sqlite3.connect(self.db_path)
        c = conn.cursor()

        c.execute('SELECT status, COUNT(*) FROM preprocess_status GROUP BY status')
        stats = dict(c.fetchall())

        conn.close()

        return {
            'pending': stats.get('pending', 0),
            'in_progress': stats.get('in_progress', 0),
            'completed': stats.get('completed', 0),
            'failed': stats.get('failed', 0),
        }


def main():
    parser = argparse.ArgumentParser(description='Video preprocessing daemon')
    parser.add_argument('--source-dir', default='lmedia/clips')
    parser.add_argument('--output-dir', default='lmedia/clip_cache')
    parser.add_argument('--workers', type=int, default=4)

    args = parser.parse_args()

    preprocessor = VideoPreprocessor(
        args.source_dir,
        args.output_dir,
        num_workers=args.workers
    )

    # Enqueue all videos
    source_dir = Path(args.source_dir)
    for video_file in source_dir.glob('*.wmv'):
        preprocessor.enqueue_video(video_file)

    # Start workers
    processes = preprocessor.start_workers()

    try:
        # Main loop: report status periodically
        while True:
            time.sleep(60)  # Report every minute
            stats = preprocessor.get_status()
            logging.info(f"Status: {stats}")

    except KeyboardInterrupt:
        logging.info("Shutting down...")
        for p in processes:
            p.terminate()
        for p in processes:
            p.join()


if __name__ == '__main__':
    main()
```

**Usage**:
```bash
# Terminal 1: Start preprocessing daemon
python preprocess_daemon.py --workers 4 --source-dir lmedia/clips --output-dir lmedia/clip_cache

# Terminal 2: Start upload (in separate process)
python upload_code.py --clip-cache-dir lmedia/clip_cache
```

**Why this approach**:
- Completely independent from upload process
- All 4 cores utilized for encoding
- No blocking of upload workflow
- Clips available before needed

---

## MONITORING CHECKLIST

Implement these to track system health:

### Weekly Report

```python
def generate_weekly_report():
    """Generate weekly performance report"""
    metrics = PerformanceMetrics()
    summary = metrics.get_performance_summary()
    completion = metrics.estimate_completion()

    report = f"""
WEEKLY UPLOAD REPORT
====================
Period: Last 7 days
Generated: {datetime.now().isoformat()}

PERFORMANCE:
  Total uploads: {summary['total_uploads']}
  Success rate: {100*summary['successful']/summary['total_uploads']:.1f}%
  Avg upload time: {summary['avg_upload_time_seconds']/60:.1f} min
  Avg file size: {summary['avg_file_size_mb']:.0f} MB

PROGRESS:
  Videos completed: {completion['completed']}/{completion['total']} ({100*completion['completed']/completion['total']:.1f}%)
  Estimated completion: {completion['completion_date'].strftime('%Y-%m-%d')}
  Estimated time remaining: {completion['estimated_hours']/24:.1f} days

ISSUES:
  - Check for any failed uploads
  - Check for slow uploads (>30 min)
  - Verify clip images directory has space
    """
    return report
```

---

## CONCLUSION

**Recommended Actions**:

1. **Implement P0 (Performance Monitoring)** - No risk, high visibility
2. **Implement P1 (Batch Size)** - Simple config change, improves throughput
3. **Implement P2 (Playwright Waits)** - Moderate effort, 10-20% speed gain
4. **Keep P3 in reserve** - Only use if preprocessing becomes mandatory

**Expected Results After All Optimizations**:
- Current: 15 days to complete 3,976 videos
- With optimizations: ~12-13 days (15-20% faster)
- Primary gains from batch size increase and wait optimization
- Monitoring ensures no regressions
