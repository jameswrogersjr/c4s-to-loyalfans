#!/usr/bin/env python3

import os
import sqlite3
from bs4 import BeautifulSoup
from datetime import datetime
from pathlib import Path
import re

def create_database():
    """Create SQLite database and table structure"""
    conn = sqlite3.connect('clips.db')
    c = conn.cursor()
    
    # Create table for clips
    c.execute('''
    CREATE TABLE IF NOT EXISTS clips (
        clip_id INTEGER PRIMARY KEY,
        title TEXT,
        image_src TEXT,
        added_date TEXT,
        category TEXT,
        price REAL,
        duration INTEGER,
        size TEXT,
        format TEXT,
        resolution TEXT,
        filename TEXT,
        image_filename TEXT,
        description TEXT
    )
    ''')
    
    conn.commit()
    return conn

def parse_datetime(date_str):
    """Convert date string to SQLite compatible datetime"""
    try:
        # First try MM/DD/YY format
        return datetime.strptime(date_str.strip(), "%m/%d/%y %I:%M %p").strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        try:
            # If that fails, try MM/DD/YYYY format
            return datetime.strptime(date_str.strip(), "%m/%d/%Y %I:%M %p").strftime("%Y-%m-%d %H:%M:%S")
        except ValueError as e:
            print(f"Error parsing date: {date_str} - {e}")
            return None

def parse_price(price_str):
    """Extract price value from string"""
    match = re.search(r'\$(\d+\.?\d*)', price_str)
    if match:
        return float(match.group(1))
    return None

def parse_size(size_str):
    """Parse size string"""
    return size_str.strip()

def parse_resolution(res_str):
    """Parse resolution string"""
    return res_str.strip()

def parse_duration(time_str):
    """Extract minutes from time string"""
    match = re.search(r'(\d+)\s*Mins', time_str)
    if match:
        return int(match.group(1))
    return None

def parse_clip(tr):
    """Parse a single clip entry from a table row"""
    clip_data = {}
    
    # Get clip ID
    try:
        item_id = tr.find('span', class_='item_id')
        if not item_id:
            # Skip rows that don't have an item ID (likely header or empty rows)
            return None
        clip_data['clip_id'] = int(item_id.text.replace('ID:', '').strip())
    except Exception as e:
        print(f"Error parsing clip ID: {e}")
        return None

    # Get image source
    try:
        img = tr.find('img', class_='icon_preview')
        clip_data['image_src'] = os.path.basename(img['src']) if img else None
    except Exception as e:
        print(f"Error parsing image source: {e}")
        clip_data['image_src'] = None

    # Get details from the first ul.item_details
    details = tr.find('td', class_='col3').find('ul', class_='item_details')
    if details:
        for li in details.find_all('li'):
            label = li.find('span', class_='item_label')
            value = li.find('span', class_='item_value')
            if label and value:
                label_text = label.text.strip().replace(':', '').lower()
                if label_text == 'added':
                    clip_data['added_date'] = parse_datetime(value.text)
                elif label_text == 'category':
                    clip_data['category'] = value.text.strip()
                elif label_text == 'price':
                    clip_data['price'] = parse_price(value.text)
                elif label_text == 'time':
                    clip_data['duration'] = parse_duration(value.text)
                elif label_text == 'size':
                    clip_data['size'] = parse_size(value.text)
                elif label_text == 'format':
                    clip_data['format'] = value.text.strip()
                elif label_text == 'resolution':
                    clip_data['resolution'] = parse_resolution(value.text)

    # Get clip details from the second ul.item_details
    clip_details = tr.find('td', class_='col4').find('ul', class_='item_details')
    if clip_details:
        # Get title
        title_link = clip_details.find('a', class_='item_title')
        if title_link:
            clip_data['title'] = title_link.text.strip()

        # Get filename and image filename
        for li in clip_details.find_all('li'):
            label = li.find('span', class_='item_label')
            if label:
                label_text = label.text.strip().replace(':', '').lower()
                if label_text == 'filename':
                    filename_span = li.find('span', class_='wrap')
                    if filename_span:
                        clip_data['filename'] = filename_span.text.strip()
                elif label_text == 'image':
                    image_span = li.find('span', class_='wrap')
                    if image_span:
                        clip_data['image_filename'] = image_span.text.strip()
                elif label_text == 'description':
                    description = li.text.replace('DESCRIPTION:', '').strip()
                    clip_data['description'] = description

    return clip_data

def main():
    print("\n=== Starting Clip Processing Script ===")
    
    # Create database connection
    print("\nInitializing database...")
    conn = create_database()
    cursor = conn.cursor()
    print("Database initialized successfully")
    
    # Read and parse HTML file
    html_file = str(Path(__file__).parent / 'html' / 'all_by_file_name_complete_files.html')
    
    print("\nReading HTML file...")
    file_size = os.path.getsize(html_file) / (1024 * 1024)  # Size in MB
    print(f"File size: {file_size:.2f} MB")
    
    with open(html_file, 'r', encoding='utf-8') as f:
        print("Parsing HTML with BeautifulSoup...")
        soup = BeautifulSoup(f, 'html.parser')
    
    # Find all clip entries (table rows)
    rows = soup.find_all('tr')
    total_rows = len(rows)
    print(f"Found {total_rows} total rows in HTML")
    
    print("\nProcessing clips...")
    processed = 0
    skipped = 0
    errors = 0
    
    for row in rows:
        clip_data = parse_clip(row)
        if clip_data:
            # Insert into database
            try:
                cursor.execute('''
                INSERT OR REPLACE INTO clips (
                    clip_id, title, image_src, added_date, category, price,
                    duration, size, format, resolution, filename, image_filename,
                    description
                ) VALUES (
                    :clip_id, :title, :image_src, :added_date, :category, :price,
                    :duration, :size, :format, :resolution, :filename, :image_filename,
                    :description
                )
                ''', clip_data)
                processed += 1
                if processed % 100 == 0:
                    percent_complete = (processed / total_rows) * 100
                    print(f"Processed {processed} clips... ({percent_complete:.1f}% complete)")
                conn.commit()
            except sqlite3.Error as e:
                print(f"Error inserting clip {clip_data.get('clip_id')}: {e}")
                errors += 1
        else:
            skipped += 1
    
    print("\n=== Processing Summary ===")
    print(f"Total rows found: {total_rows}")
    print(f"Successfully processed: {processed}")
    print(f"Skipped rows: {skipped}")
    print(f"Errors encountered: {errors}")
    print(f"Success rate: {(processed/total_rows)*100:.1f}%")
    
    # Get database file size
    db_size = os.path.getsize('clips.db') / (1024 * 1024)  # Size in MB
    print(f"Database size: {db_size:.2f} MB")
    
    # Close database connection
    conn.close()
    print("\nDatabase connection closed")
    print("=== Processing Complete ===\n")

if __name__ == "__main__":
    main()