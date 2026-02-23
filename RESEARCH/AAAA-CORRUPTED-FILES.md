# Corrupted/Unrecoverable Files

This document tracks video files that cannot be processed due to corruption or encryption.

---

## 1. bbwfactor.wmv

**Status**: DELETED - Unrecoverable (DRM Encrypted)

### Database Entry

| Field | Value |
|-------|-------|
| clip_id | 1072233 |
| title | BBW Factor X TWO |
| image_src | bbwfactor_0001.jpg |
| added_date | 2008-01-05 09:00:00 |
| category | BBW |
| price | 9.99 |
| duration | 9 (minutes) |
| size | 14 Mb |
| format | wmv |
| resolution | (empty) |
| filename | bbwfactor.wmv |
| image_filename | bbwfactor_0001.jpg |
| description | Here are 2 ladys that are very different from each other. our first model works at a floral store and is is very meek and mild submissive type, who we start the... |

### Analysis (2026-01-31)

**Problem**: Preview generation failed with "Could not determine video duration"

**Investigation**:

1. **File inspection**:
   - Size: 14,573,239 bytes (14MB)
   - `file` command: Reports as "data" (not recognized as video)
   - ffprobe: "Invalid data found when processing input"

2. **Header comparison**:
   ```
   Valid WMV:    30 26 b2 75 8e 66 cf 11 (ASF GUID header)
   bbwfactor.wmv: b3 de 32 f3 9b e4 8f 48 (garbage/encrypted)
   ```

3. **Format detection**: Tested as AVI, MPEG, MOV, MP4, FLV, H264, MJPEG - all failed.

4. **Entropy analysis**:
   - Shannon entropy: 7.9881 bits/byte (max 8.0)
   - All 256 byte values present with near-uniform distribution
   - This indicates encrypted content, not corruption

**Conclusion**: File is Windows Media DRM-encrypted. The original content was protected and the DRM license is no longer available (server defunct, license expired, or tied to different hardware). Without the decryption key, the content is permanently unrecoverable.

**Action Taken**:
- File deleted from `lmedia/clips/`
- clip_id 1072233 added to `skip_list.txt`

---

## 2. professionalmexicanfeet.MP4

**Status**: CORRUPT - Truncated MP4 (moov atom missing)

### Database Entry

| Field | Value |
|-------|-------|
| clip_id | 22642573 |
| title | Professional Mexican Feet |
| image_src | thumb_22642573.jpg |
| added_date | 2020-01-19 12:30:00 |
| category | SOLES |
| price | 5.99 |
| duration | 6 (minutes) |
| size | 210 Mb |
| format | MP4 |
| resolution | 1280x720 |
| filename | professionalmexicanfeet.MP4 |
| image_filename | generated_22642573.gif |
| description | Here we have the professional Mexican feet of Evelin age 66, standing 5 foot 1 tall with a shoe size of 6.5 Here we see Evelin first start off wearing her black... |

### Analysis (2026-01-31)

**Problem**: Found during skip_list audit - file meets preview criteria but ffprobe fails.

**Investigation**:

1. **File inspection**:
   - Size: 219,494,208 bytes (209MB)
   - `file` command: Reports as "data" (not recognized as video)
   - ffprobe: "moov atom not found"

2. **Diagnosis**: The MP4 container is missing its `moov` atom, which contains essential metadata (codec info, duration, sample tables). This typically happens when:
   - File transfer was interrupted before completion
   - Recording was stopped abnormally
   - File was truncated during copy/backup

**Conclusion**: The file is a truncated MP4. The video data may be present but is unplayable without the moov atom. Recovery would require either:
- Finding the original complete file
- Using specialized tools like `untrunc` with a reference file of the same codec

**Action Taken**:
- clip_id 22642573 remains in `skip_list.txt`
- File retained in case recovery is attempted later

---
