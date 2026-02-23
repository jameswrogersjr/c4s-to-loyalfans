#!/usr/bin/env python3
"""
External monitor for LoyalFans upload automation.
Watches logs for errors and can send commands via shared memory.

Usage:
    python monitor.py                  # Monitor and auto-abort on 3 consecutive failures
    python monitor.py --send quit      # Send quit command
    python monitor.py --send pause     # Send pause command
    python monitor.py --tail           # Just tail the log
"""

import argparse
import time
import re
import sys
from pathlib import Path
from datetime import datetime

import shared_commands
import shared_log


def find_latest_log():
    """Find the most recent log file"""
    log_files = sorted(Path(".").glob("loyalfans_upload_*.log"),
                       key=lambda p: p.stat().st_mtime, reverse=True)
    return log_files[0] if log_files else None


def tail_log(follow=True, callback=None):
    """Tail the log file, optionally calling callback for each line"""
    log_file = find_latest_log()
    if not log_file:
        print("No log file found")
        return

    print(f"Tailing: {log_file}")

    with open(log_file, 'r') as f:
        # Go to end
        f.seek(0, 2)

        while True:
            line = f.readline()
            if line:
                line = line.rstrip()
                print(line)
                if callback:
                    callback(line)
            elif follow:
                time.sleep(0.1)
            else:
                break


def monitor_for_failures(max_consecutive=3):
    """
    Monitor log for consecutive failures.
    Sends quit command if max_consecutive failures detected.
    """
    consecutive_failures = 0
    last_video = None

    # Patterns
    failure_pattern = re.compile(r'(All \d+ attempts failed|Error.*upload|Failed to upload|Attempt \d+ failed)')
    success_pattern = re.compile(r'Successfully (published|uploaded)')
    video_pattern = re.compile(r'Processing video \d+ of \d+: (.+) \(ID:')

    def check_line(line):
        nonlocal consecutive_failures, last_video

        # Track current video
        video_match = video_pattern.search(line)
        if video_match:
            last_video = video_match.group(1)
            return

        # Check for success - reset counter
        if success_pattern.search(line):
            if consecutive_failures > 0:
                print(f"\n[MONITOR] Success detected, resetting failure counter (was {consecutive_failures})")
            consecutive_failures = 0
            return

        # Check for failure
        if failure_pattern.search(line):
            consecutive_failures += 1
            print(f"\n[MONITOR] Failure #{consecutive_failures}: {line[:80]}")

            if consecutive_failures >= max_consecutive:
                print(f"\n{'='*60}")
                print(f"[MONITOR] ABORTING: {consecutive_failures} consecutive failures detected!")
                print(f"[MONITOR] Last video: {last_video}")
                print(f"[MONITOR] Sending quit command...")
                print(f"{'='*60}\n")

                shared_commands.send_quit(
                    reason=f"{consecutive_failures} consecutive failures. Last: {last_video}"
                )
                return True  # Signal to stop monitoring

        return False

    print(f"[MONITOR] Watching for {max_consecutive} consecutive failures...")
    print(f"[MONITOR] Will send quit command if threshold reached.")
    print(f"[MONITOR] Press Ctrl+C to stop monitoring.\n")

    log_file = find_latest_log()
    if not log_file:
        print("[MONITOR] Waiting for log file...")
        while not log_file:
            time.sleep(1)
            log_file = find_latest_log()

    print(f"[MONITOR] Tailing: {log_file}\n")

    try:
        with open(log_file, 'r') as f:
            # Go to end
            f.seek(0, 2)

            while True:
                line = f.readline()
                if line:
                    line = line.rstrip()
                    print(line)
                    if check_line(line):
                        print("\n[MONITOR] Quit command sent. Exiting monitor.")
                        break
                else:
                    # Check if log file changed (new run started)
                    new_log = find_latest_log()
                    if new_log and new_log != log_file:
                        print(f"\n[MONITOR] New log detected: {new_log}")
                        log_file = new_log
                        f.close()
                        f = open(log_file, 'r')
                        consecutive_failures = 0  # Reset for new run
                    time.sleep(0.1)

    except KeyboardInterrupt:
        print("\n[MONITOR] Stopped by user.")


def send_command(action, reason=None):
    """Send a command via shared memory"""
    print(f"Sending command: {action}")
    if reason:
        print(f"  Reason: {reason}")

    success = shared_commands.send_command(action, reason=reason)
    if success:
        print("Command sent successfully.")
    else:
        print("Failed to send command!")
    return success


def main():
    parser = argparse.ArgumentParser(description='Monitor LoyalFans upload automation')
    parser.add_argument('--send', choices=['quit', 'pause', 'resume', 'skip', 'stop'],
                        help='Send a command')
    parser.add_argument('--reason', help='Reason for command (optional)')
    parser.add_argument('--tail', action='store_true', help='Just tail the log')
    parser.add_argument('--failures', type=int, default=3,
                        help='Number of consecutive failures before abort (default: 3)')

    args = parser.parse_args()

    if args.send:
        send_command(args.send, args.reason)
    elif args.tail:
        tail_log()
    else:
        monitor_for_failures(args.failures)


if __name__ == "__main__":
    main()
