# LoyalFans Upload Automation - Current Plan

## Program Execution Flow Chart

```mermaid
flowchart TD
    Start[Start Script] --> LoadDB[Load Video Entries from Database]
    LoadDB --> InitBrowser[Initialize Browser & Context]
    InitBrowser --> Login[Login to LoyalFans]
    Login --> NextVideo{Next Video Available?}
    
    NextVideo -->|Yes| AttemptUpload[Attempt Upload]
    NextVideo -->|No| End[End Script]
    
    AttemptUpload --> ClickMenu[Click Menu Trigger]
    ClickMenu --> ClickNewVideo[Click New Video Button]
    ClickNewVideo --> FillForm[Fill Upload Form]
    FillForm --> UploadFiles[Upload Video & Cover Files]
    UploadFiles --> Publish[Publish Video]
    
    Publish --> Success{Success?}
    Success -->|Yes| SaveProcessed[Save as Processed]
    Success -->|No| HandleError[Error Handling]
    
    SaveProcessed --> NextVideo
    HandleError --> NavigateStore[Navigate to Store Page]
    NavigateStore --> NextVideo
    
    subgraph Error Flow
        HandleError --> TakeScreenshot[Take Error Screenshot]
    end
    
    subgraph Form Fill Process
        FillForm --> FillTitle[Fill Title]
        FillTitle --> FillDesc[Fill Description]
        FillDesc --> SetTags[Set Tags]
        SetTags --> SetPrice[Set Price]
    end
```

## Step-by-Step Program Execution

1. **Initialization**
   - Load processed clip IDs from tracking file
   - Connect to SQLite database and load unprocessed video entries
   - Initialize Playwright and launch browser

2. **Authentication**
   - Navigate to LoyalFans.com
   - Enter login credentials and handle CAPTCHAs if needed
   - Navigate to store page after successful login

3. **Video Processing Loop**
   - For each video entry:
     - Click menu trigger (.lf-arrow-2-down)
     - Click "New Video" button
     - Wait for form to load
     - Fill title, description fields
     - Upload main video file and wait
     - Upload cover image if available
     - Upload preview video if available
     - Add tags (C4S tag and category tag)
     - Set price
     - Publish video to store
     - Save clip ID as processed if successful
     - On error: Take screenshot, navigate back to store page, continue to next video

4. **Finalization**
   - Display upload summary (success/failure counts)
   - Close browser and save trace recording

## Current Issues Analysis

Analyzing the execution log, I've identified several key patterns:

1. **Element Visibility Issues**

   ```
   element is outside of the viewport
   ```

   The `.lf-arrow-2-down` menu trigger is often not visible in the viewport.

2. **Pointer Event Interception**

   ```
   <div class="chat-box active">…</div> intercepts pointer events
   ```

   The active chat box is blocking clicks on UI elements.

3. **Overlay Interference**

   ```
   <div class="cdk-overlay-backdrop cdk-overlay-transparent-backdrop cdk-overlay-backdrop-showing"></div> from <div class="cdk-overlay-container">…</div> subtree intercepts pointer events
   ```

   Overlay elements are blocking interaction after attempting to close the chat box.

4. **Success/Failure Pattern**
   Successful uploads alternate with failed uploads, suggesting the UI state after a successful upload is causing issues with the next upload attempt.

## Improvement Plan

### 1. Implement Multiple Upload Attempts

```python
def upload_with_retries(page, video_data, max_attempts=3):
    """Attempt to upload a video with multiple retries"""
    attempt = 1
    
    while attempt <= max_attempts:
        logging.info(f"Upload attempt {attempt} of {max_attempts} for {video_data['title']}")
        
        try:
            result = upload_single_video(page, video_data)
            if result:
                return True  # Success
        except Exception as e:
            logging.error(f"Attempt {attempt} failed: {e}")
            
            # Take screenshot on error
            screenshot_path = f"error_screenshots/attempt_{attempt}_{video_data['clip_id']}_{int(time.time())}.png"
            page.screenshot(path=screenshot_path)
            
            # Wait before retry
            time.sleep(2)
        
        attempt += 1
        
    # If we get here, all attempts failed
    logging.error(f"All {max_attempts} attempts failed for {video_data['title']}")
    return False
```

### 2. Fix Record Advancement Logic

Modify the main loop to continue with the current record until successful or all retries exhausted:

```python
# In main function:
for idx, video in enumerate(video_entries, 1):
    success = False
    
    while not success:
        logging.info(f"\nProcessing video {idx} of {len(video_entries)}: {video['title']}")
        
        try:
            # Try uploading with retries
            success = upload_with_retries(page, video, max_attempts=3)
            
            if success:
                success_count += 1
                logging.info(f"✅ Successfully uploaded video: {video['title']}")
            else:
                # After all retries failed, prompt user for help
                print("\n" + "=" * 70)
                print(f"FAILED TO UPLOAD: {video['title']} after multiple attempts")
                print("=" * 70)
                print("Options:")
                print("1. Press ENTER to skip this video and continue")
                print("2. Type 'manual' to manually upload this video")
                print("3. Type 'quit' to exit")
                
                choice = input("Your choice: ").strip().lower()
                if choice == "manual":
                    print("Please manually upload this video.")
                    input("Press ENTER when finished to continue...")
                    success = True  # Assume manual success
                elif choice == "quit":
                    raise KeyboardInterrupt("User requested to quit")
                else:
                    # Skip this video
                    logging.info(f"Skipping video: {video['title']}")
                    failure_count += 1
                    success = True  # Mark as handled to move to next video
        except KeyboardInterrupt:
            raise
        except Exception as e:
            failure_count += 1
            logging.error(f"Unexpected error: {str(e)}")
            success = False  # Will retry
```

### 3. Enable Browser Scrollbars and Fix Viewport Size

Modify browser context creation to ensure scrollbars are enabled:

```python
context = browser.new_context(
    viewport={"width": 1366, "height": 768},  # More standard size with scrollbars visible
    accept_downloads=True,
    has_touch=False,  # Disable touch to ensure scrollbar display
)

# Add scrollbar visibility check
page.add_init_script("""
    document.documentElement.style.overflow = 'auto';
    document.body.style.overflow = 'auto';
""")
```

### 4. Fix Chat Box Handling

Create a smarter chat box handler that checks its state before attempting to close:

```python
def handle_chat_box(page):
    """Smart chat box handling - only close if it's actually open"""
    try:
        # First check if there's an active chat box that's visible
        chat_box = page.locator("div.chat-box.active")
        if chat_box.count() > 0 and chat_box.is_visible():
            logging.info("Chat box is open - attempting to close it")
            
            # Look for close button inside chat box
            close_button = chat_box.locator(".close-btn")
            if close_button.count() > 0 and close_button.is_visible():
                close_button.click(force=True)
                logging.info("Clicked chat box close button")
            else:
                # Try alternative close strategy
                chat_box.locator("header").click(force=True)
                logging.info("Clicked chat box header as alternative close method")
                
            # Wait for chat box to close
            page.wait_for_timeout(500)
            return True
        else:
            logging.info("Chat box not found or already closed")
            return False
    except Exception as e:
        logging.debug(f"Error handling chat box: {e}")
        return False
```

### 5. Eliminate Page Navigation Between Uploads

Remove all page reloads and URL navigations after successful uploads:

```python
# In upload_single_video function:
# After successful publish:
logging.info("Successfully published video, preparing for next upload")

# Do NOT navigate to new page or reload
# Remove: page.goto("https://www.loyalfans.com/store")

# Instead, wait for UI to return to ready state
try:
    # Wait for dialog to close and page to stabilize
    page.wait_for_timeout(1000)  # Brief wait for UI animations
    
    # Ensure we're back at the store view
    store_indicator = page.locator(".store-container, .video-store-page")
    if store_indicator.count() > 0:
        logging.info("Store page UI is ready for next upload")
    else:
        logging.warning("Store page UI indicator not found after publish")
except Exception as e:
    logging.error(f"Error waiting for UI ready state: {e}")
```

### 6. Improved Button Clicking Strategy

Create a robust element interaction approach to handle hidden elements and overlays:

```python
def robust_click(page, selector, description="element", timeout=5000, force=False):
    """Robust element clicking with multiple strategies"""
    logging.info(f"Attempting to click {description}: {selector}")
    
    try:
        # Attempt 1: Standard click
        element = page.locator(selector)
        if element.count() == 0:
            logging.warning(f"{description} not found")
            return False
            
        # Check if element is in viewport
        is_visible = page.evaluate("""(selector) => {
            const el = document.querySelector(selector);
            if (!el) return false;
            
            const rect = el.getBoundingClientRect();
            return (
                rect.top >= 0 &&
                rect.left >= 0 &&
                rect.bottom <= window.innerHeight &&
                rect.right <= window.innerWidth
            );
        }""", selector)
        
        if not is_visible:
            logging.info(f"{description} is outside viewport, scrolling into view")
            # Scroll element into view
            page.evaluate(f"document.querySelector('{selector}').scrollIntoView({{behavior: 'smooth', block: 'center'}});")
            page.wait_for_timeout(500)
        
        # Try standard click first
        element.click(timeout=timeout, force=force)
        return True
    except Exception as e:
        logging.warning(f"Standard click failed: {e}")
        
    try:
        # Attempt 2: JS click as fallback
        logging.info(f"Trying JavaScript click for {description}")
        page.evaluate(f"document.querySelector('{selector}').click();")
        return True
    except Exception as e:
        logging.error(f"All click attempts failed for {description}: {e}")
        return False
```

## Next Steps

1. Implement the retry mechanism first to ensure we don't skip problematic videos
2. Fix the viewport/scrollbar issues to ensure all elements are accessible
3. Improve chat box handling to prevent toggle issues
4. Eliminate navigation between uploads to maintain UI state
5. Add robust element interaction for better reliability
6. Test with a small batch of videos to verify improvements

This plan addresses all the identified issues while maintaining the core functionality of the script. The implementation focuses on making the automation more resilient to UI challenges without changing the fundamental upload logic.
