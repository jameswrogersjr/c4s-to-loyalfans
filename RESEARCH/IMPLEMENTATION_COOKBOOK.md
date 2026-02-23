# Implementation Cookbook: Performance Optimizations
## Step-by-Step Code Changes and Testing

---

## RECIPE 1: ADD PERFORMANCE MONITORING

### Difficulty: Easy | Time: 1-2 hours | Risk: Very Low

### Step 1.1: Create Performance Monitor Module
**File**: Create `./perf_monitor.py`

```python
"""
Simple performance monitoring for upload workflow.
Tracks timing and estimates completion.
"""

import sqlite3
import time
import logging
from datetime import datetime, timedelta
from contextlib import contextmanager
from pathlib import Path

class PerfDB:
    """Performance metrics database"""

    def __init__(self, db_path="performance.db"):
        self.db_path = db_path
        self._init()

    def _init(self):
        """Create schema"""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute('''
            CREATE TABLE IF NOT EXISTS videos (
                clip_id INTEGER PRIMARY KEY,
                total_seconds REAL,
                file_mb REAL,
                success BOOLEAN,
                timestamp TEXT
            )
            ''')
            conn.commit()

    def log(self, clip_id, total_seconds, file_mb, success=True):
        """Log video completion"""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute('''
            INSERT OR REPLACE INTO videos
            VALUES (?, ?, ?, ?, ?)
            ''', (clip_id, total_seconds, file_mb, success, datetime.now().isoformat()))
            conn.commit()

    def summary(self):
        """Get performance summary"""
        with sqlite3.connect(self.db_path) as conn:
            c = conn.cursor()

            c.execute('''
            SELECT
                COUNT(*) as total,
                SUM(success) as succeeded,
                AVG(total_seconds) as avg_sec,
                AVG(file_mb) as avg_mb
            FROM videos
            WHERE timestamp > datetime('now', '-7 days')
            ''')

            total, succeeded, avg_sec, avg_mb = c.fetchone()

            c.execute('SELECT COUNT(*) FROM (SELECT DISTINCT clip_id FROM videos WHERE success)')
            total_completed = c.fetchone()[0]

            c.execute('SELECT COUNT(*) FROM clips')
            total_videos = c.fetchone()[0]

            if not total:
                return None

            return {
                'total_week': total,
                'success_rate': 100 * succeeded / total if total else 0,
                'avg_time_min': avg_sec / 60 if avg_sec else 0,
                'avg_file_mb': avg_mb or 0,
                'completed': total_completed,
                'total_videos': total_videos,
                'remaining': total_videos - total_completed,
                'days_remaining': (total_videos - total_completed) * (avg_sec or 900) / 3600 / 24 if avg_sec else 0,
            }

@contextmanager
def timer(label=""):
    """Simple timing context manager"""
    start = time.time()
    try:
        yield
    finally:
        elapsed = time.time() - start
        if label:
            logging.debug(f"{label}: {elapsed:.1f}s")

# Usage example:
# perf = PerfDB()
# with timer("upload"):
#     upload_video(...)
# perf.log(clip_id, elapsed, file_size_mb)
# print(perf.summary())
```

### Step 1.2: Integrate into upload_code.py

Find the main upload loop (around line 800-900) and wrap with timing:

```python
# ADD THESE IMPORTS at top of upload_code.py
from perf_monitor import PerfDB, timer

# ADD INITIALIZATION after config
perf_db = PerfDB()

# WRAP main upload in timing context
def upload_batch(video_entries):
    """Upload batch of videos"""
    global perf_db

    for idx, video in enumerate(video_entries):
        clip_id = video['clip_id']
        file_path = Path(CONFIG['VIDEO_DIR']) / video['filename']
        file_mb = file_path.stat().st_size / (1024*1024)

        success = False
        try:
            with timer(f"upload_video_{clip_id}") as t:
                # ... existing upload code ...
                success = upload_single_video(video, page)

            # Log success
            perf_db.log(clip_id, elapsed, file_mb, success=True)

        except Exception as e:
            logging.error(f"Upload failed: {e}")
            perf_db.log(clip_id, elapsed, file_mb, success=False)

        # Print progress
        if idx % 5 == 0:  # Every 5 videos
            summary = perf_db.summary()
            if summary:
                logging.info(f"""
                Progress: {summary['completed']}/{summary['total_videos']}
                Success rate: {summary['success_rate']:.1f}%
                Avg time: {summary['avg_time_min']:.1f} min
                Estimated: {summary['days_remaining']:.1f} days remaining
                """)
```

### Step 1.3: Test

```bash
# Run a small test batch
python upload_code.py --limit 3

# Check results
sqlite3 performance.db "SELECT * FROM videos LIMIT 5;"

# Get summary
python -c "
from perf_monitor import PerfDB
db = PerfDB()
s = db.summary()
if s:
    print(f'Completed: {s[\"completed\"]}/{s[\"total_videos\"]}')
    print(f'Avg time: {s[\"avg_time_min\"]:.1f} min/video')
    print(f'Est. complete in: {s[\"days_remaining\"]:.1f} days')
"
```

---

## RECIPE 2: INCREASE BATCH SIZE

### Difficulty: Trivial | Time: 5 minutes | Risk: Very Low

### Step 2.1: Update Config

In `upload_code.py`, find the CONFIG dictionary (around line 54):

**BEFORE**:
```python
CONFIG = {
    # ...
    "BATCH_SIZE": 10,
    "BATCH_SPREAD_HOURS": 0,
    # ...
}
```

**AFTER**:
```python
CONFIG = {
    # ...
    "BATCH_SIZE": 25,  # Increase from 10
    "BATCH_SPREAD_HOURS": 8,  # Spread over 8 hours instead of all-at-once
    # ...
}
```

### Step 2.2: Impact Analysis

```python
# Verify the math:

# OLD configuration:
batch_size_old = 10
videos_per_day = (24 * 60) / (batch_size_old * 15)  # ~96 videos/day
days_to_complete = 3976 / videos_per_day

# NEW configuration:
batch_size_new = 25
videos_per_day = (24 * 60) / (batch_size_new * 15)  # ~96 videos/day (same)
# BUT: 60% fewer batches to process
batches_old = 3976 / 10  # 398 batches
batches_new = 3976 / 25  # 159 batches
batch_savings = batches_old - batches_new  # 239 fewer batches!

# Savings from reduced login overhead
print(f"Reduction: {batch_savings} fewer login cycles")
print(f"Time savings: ~{batch_savings * 2}min = {batch_savings * 2 / 60:.1f}h")
```

### Step 2.3: Test

```bash
# Test with new batch size
python upload_code.py --limit 25  # Test full new batch size

# Verify spread is working
# Watch logs for inter-upload delays of ~19 minutes (8 hours / 25 videos)
tail -f loyalfans_upload_*.log | grep -i "spread\|wait"
```

---

## RECIPE 3: OPTIMIZE PLAYWRIGHT WAITS

### Difficulty: Medium | Time: 2-3 hours | Risk: Low

### Step 3.1: Find Current Wait Patterns

In `upload_code.py`, search for all instances of:
- `page.wait_for_load_state()`
- `page.wait_for_timeout()`

```bash
grep -n "wait_for_load_state\|wait_for_timeout" upload_code.py
```

### Step 3.2: Replace with Targeted Waits

**PATTERN 1: After page.goto() - Wait for DOM only**

**BEFORE**:
```python
page.goto(url)
page.wait_for_load_state('networkidle')  # Could be 5-10 seconds
time.sleep(random.randint(500, 1500))     # Extra safety delay
page.fill('#title', title)
```

**AFTER**:
```python
page.goto(url, wait_until='domcontentloaded')  # Faster, page interactive
page.locator('#title').wait_for(timeout=3000)  # Wait for specific field
page.fill('#title', title)
# No extra sleep needed
```

**PATTERN 2: After form submission - Wait for success message**

**BEFORE**:
```python
page.click('#submit')
page.wait_for_load_state('networkidle')
time.sleep(2000)  # Hope this is long enough
if page.url() == success_url:
    logging.info("Success")
```

**AFTER**:
```python
page.click('#submit')
# Wait for actual success indicator
page.locator('.success-message, .upload-complete').wait_for(timeout=30000)
logging.info("Success confirmed")
```

**PATTERN 3: During file upload - Wait for progress completion**

**BEFORE**:
```python
page.locator('#file_input').upload_file(file_path)
page.wait_for_timeout(30000)  # Wait 30s hoping upload finishes
# Hope it actually completed
```

**AFTER**:
```python
page.locator('#file_input').upload_file(file_path)
# Wait for progress bar to disappear or percentage to reach 100%
page.locator('.upload-progress').wait_for(state='hidden', timeout=600000)
# Now upload is definitely complete
```

### Step 3.3: Safe Refactoring Approach

```python
# Create helper function to avoid mistakes
def wait_for_page_ready(page, timeout=5000):
    """Wait for page to be interactive"""
    page.wait_for_load_state('domcontentloaded', timeout=timeout)

def wait_for_element(page, selector, timeout=5000):
    """Wait for specific element"""
    page.locator(selector).wait_for(timeout=timeout)

def wait_for_upload_complete(page, timeout=600000):
    """Wait for upload to complete"""
    # Either wait for progress to hide or success message
    try:
        page.locator('.upload-progress').wait_for(state='hidden', timeout=timeout)
    except:
        pass  # Progress may already be hidden
    page.locator('.success-message').wait_for(timeout=timeout)

# Usage in upload code:
page.goto(url)
wait_for_page_ready(page)
wait_for_element(page, '#title')
page.fill('#title', title)
```

### Step 3.4: Test Systematically

```python
# A/B test with timing
import time

def measure_upload_time(use_optimized=False):
    """Compare old vs new wait strategy"""
    start = time.time()

    if use_optimized:
        page.goto(url, wait_until='domcontentloaded')
        page.locator('#title').wait_for()
    else:
        page.goto(url)
        page.wait_for_load_state('networkidle')
        time.sleep(1)

    elapsed = time.time() - start
    return elapsed

# Run 5 times each, compare
old_times = [measure_upload_time(False) for _ in range(5)]
new_times = [measure_upload_time(True) for _ in range(5)]

print(f"Old average: {sum(old_times)/len(old_times):.2f}s")
print(f"New average: {sum(new_times)/len(new_times):.2f}s")
print(f"Speedup: {sum(old_times)/sum(new_times):.1%}")
```

---

## RECIPE 4: BACKGROUND PREPROCESSOR (If Needed)

### Difficulty: High | Time: 4-6 hours | Risk: Medium | Priority: P3

Only implement if preprocessing becomes mandatory.

### Step 4.1: Check if Already Needed

```bash
# Are there clips in the expected directory?
ls -la lmedia/clip_images/ | head -10

# How many clips vs videos?
echo "Clips:" && ls -la lmedia/clip_images/*.mp4 | wc -l
sqlite3 clips.db "SELECT COUNT(*) FROM clips;" | xargs echo "Videos:"

# If counts match, preprocessing already done!
```

### Step 4.2: Create Daemon

See `preprocess_daemon.py` in OPTIMIZATION_RECOMMENDATIONS.md

### Step 4.3: Integration

Add to `upload_code.py`:

```python
# At startup
preprocessor = None
if BACKGROUND_PREPROCESSING_ENABLED:
    preprocessor = VideoPreprocessor('lmedia/clips', 'lmedia/clip_cache')
    preprocessor.start_workers()

# Before uploading each video
if preprocessor:
    # Block if clips not ready (with timeout)
    if not preprocessor.is_ready(video['clip_id']):
        logging.info(f"Waiting for clips {video['clip_id']}")
        preprocessor.wait_for_ready(video['clip_id'], timeout=900)

# Upload continues with pre-extracted clips
```

---

## TESTING CHECKLIST

### Before Going Live with Optimizations

- [ ] Performance monitoring captures correct metrics
- [ ] Batch size increase doesn't cause issues
- [ ] Playwright waits don't cause timeouts
- [ ] Upload success rate stays >95%
- [ ] No memory leaks over 24-hour run
- [ ] Completion estimates are accurate

### Test Matrix

```bash
# 1. Small test (3 videos)
python upload_code.py --limit 3
# Expected: 30-45 minutes
# Check: logs, database, screenshots

# 2. Medium test (10 videos, old batch size)
CONFIG['BATCH_SIZE'] = 10
python upload_code.py --limit 10
# Expected: 2-2.5 hours
# Check: timing, success rate

# 3. Large test (25 videos, new batch size)
CONFIG['BATCH_SIZE'] = 25
python upload_code.py --limit 25
# Expected: 4-5 hours
# Check: spread timing, completion estimation

# 4. Monitor for 24 hours
python upload_code.py
# Let it run overnight
# Check: memory usage, disk space, error logs
```

---

## MONITORING COMMANDS

```bash
# Watch performance in real-time
watch -n 60 'sqlite3 performance.db "SELECT COUNT(*) as videos_done FROM videos; SELECT AVG(total_seconds)/60 as avg_min FROM videos LIMIT 100;"'

# Check estimated completion
python -c "
import sqlite3
from datetime import datetime, timedelta

db = sqlite3.connect('performance.db')
c = db.cursor()

c.execute('SELECT COUNT(*) FROM videos WHERE success')
done = c.fetchone()[0]

c.execute('SELECT AVG(total_seconds) FROM videos')
avg_sec = c.fetchone()[0] or 900

total = 3976
remaining = total - done
hours = remaining * avg_sec / 3600

est_complete = datetime.now() + timedelta(hours=hours)
print(f'Done: {done}/{total}')
print(f'Avg time: {avg_sec/60:.1f} min/video')
print(f'ETA: {hours:.1f} hours ({hours/24:.1f} days)')
print(f'Completion: {est_complete.strftime(\"%Y-%m-%d %H:%M\")}')"

# Check for failures
sqlite3 performance.db "SELECT COUNT(*) FROM videos WHERE NOT success;"

# Check slowest videos
sqlite3 performance.db "SELECT clip_id, total_seconds/60 as min FROM videos ORDER BY total_seconds DESC LIMIT 10;"
```

---

## ROLLBACK PROCEDURES

If something breaks, revert changes:

### Rollback Performance Monitoring
```bash
# Just stop using it (no side effects)
rm performance.db
# Remove perf_monitor imports from upload_code.py
```

### Rollback Batch Size
```python
# In upload_code.py, revert to:
CONFIG['BATCH_SIZE'] = 10
CONFIG['BATCH_SPREAD_HOURS'] = 0
```

### Rollback Playwright Waits
```bash
# If waits are timing out, revert to original patterns:
git checkout -- upload_code.py
# Or manually restore `page.wait_for_load_state('networkidle')`
```

---

## COMMON ISSUES AND FIXES

### Issue: Performance monitor causes lag
**Cause**: Sqlite3 writes blocking main thread
**Fix**: Use `sqlite3` with `timeout=5` parameter or move logging to separate thread

```python
sqlite3.connect(db_path, timeout=5)
```

### Issue: Upload times vary wildly (10-30 min)
**Cause**: Network variability, LoyalFans server load
**Fix**: This is expected. Batch spread helps normalize load

```python
CONFIG['BATCH_SPREAD_HOURS'] = 8  # Spread uploads across 8 hours
```

### Issue: Playwright waits timeout
**Cause**: Page took longer than expected to load
**Fix**: Increase timeout or add fallback

```python
try:
    page.locator(selector).wait_for(timeout=5000)
except TimeoutError:
    logging.warning(f"Timeout waiting for {selector}, continuing anyway")
    # Sometimes the element is there but wait failed
```

### Issue: Completion estimate is wrong
**Cause**: Early data not representative (first videos slow due to login overhead)
**Fix**: Skip first N videos when calculating average

```python
c.execute('SELECT AVG(total_seconds) FROM videos WHERE clip_id > 10')
```

---

## RECOMMENDED DEPLOYMENT ORDER

1. **Deploy Performance Monitoring First** (P0)
   - No risk, maximum visibility
   - Run for 1-2 days to collect baseline data
   - Identify any anomalies

2. **Deploy Batch Size Increase** (P1)
   - Simple config change
   - Monitor for 24 hours
   - Should see ~5-10% speedup

3. **Deploy Playwright Optimizations** (P2)
   - More complex, higher risk
   - Test with --limit 25 first
   - Monitor success rate carefully

4. **Background Preprocessor** (P3)
   - Only if needed
   - Test in separate environment first
   - Can always revert to pre-existing clips

---

## SUCCESS CRITERIA

After all optimizations:
- **Upload success rate**: >95%
- **Average time per video**: <15 minutes
- **Estimated completion**: <12 days
- **Memory usage**: <500 MB peak
- **No timeout failures**: 0 browser disconnects

If you see these, optimizations are working.
