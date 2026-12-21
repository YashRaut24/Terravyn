# MongoDB Atlas Backup & Restore Runbook

This runbook defines backup, retention, verification, and disaster-recovery procedures for Terravyn's MongoDB Atlas cluster (`analyses`, `traces`, `users`, `sessions`, `analysis_jobs`, `analysis_events`, `analysis_event_counters`, `search_cache`, `rate_limits`).

---

## 1. Automated Backups (Atlas Cloud Backup)

For staging and production clusters (M10+ recommended):

1. Open **Atlas → Cluster → Backup** and enable **Cloud Backup**.
2. Recommended snapshot policy:
   - **Hourly** snapshots retained for **24 hours**
   - **Daily** snapshots retained for **7 days**
   - **Weekly** snapshots retained for **4 weeks**
   - **Monthly** snapshots retained for **6 months**
3. Enable **Continuous Cloud Backup (Point-in-Time Restore)** with a **24-hour** window for production (`RPO ≤ 5 min`, `RTO ≤ 30 min`).
4. Note: ephemeral collections (`search_cache`, `rate_limits`, `sessions`, `analysis_events`, `analysis_event_counters`) rebuild automatically or expire via TTL indexes and do not require long-term archival.

---

## 2. Manual Logical Backup (`mongodump`)

Use `mongodump` before destructive schema changes or when operating on an Atlas M0/M2 free tier without Cloud Backup.

### Bash / macOS / Linux
```bash
export MONGODB_URI="mongodb+srv://<user>:<password>@<cluster>.mongodb.net"
export BACKUP_DIR="backups/terravyn-$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$BACKUP_DIR"

mongodump \
  --uri="$MONGODB_URI" \
  --db=terravyn_prod \
  --gzip \
  --archive="$BACKUP_DIR/terravyn_prod.archive.gz"
```

### Windows PowerShell
```powershell
$timestamp = (Get-Date).ToUniversalTime().ToString("yyyyMMddTHHmmssZ")
$backupDir = "backups\terravyn-$timestamp"
New-Item -ItemType Directory -Force -Path $backupDir | Out-Null

mongodump `
  --uri="$env:MONGODB_URI" `
  --db=terravyn_prod `
  --gzip `
  --archive="$backupDir\terravyn_prod.archive.gz"
```

Store encrypted backup archives off-host (e.g., S3/GCS with lifecycle expiration) and **never** commit backups into Git.

---

## 3. Restore Procedure (`mongorestore`)

### Pre-Restore Checklist
1. Scale down or pause `terravyn-worker` so in-flight jobs do not mutate records mid-restore.
2. Restore into a **fresh staging database** first whenever possible to validate integrity before touching production.
3. Verify the target `MONGODB_DB_NAME` matches the intended environment (`terravyn_staging` vs `terravyn_prod`).

### Restore Command
```bash
mongorestore \
  --uri="$MONGODB_URI" \
  --gzip \
  --archive="backups/<timestamp>/terravyn_prod.archive.gz" \
  --nsFrom="terravyn_prod.*" \
  --nsTo="terravyn_prod_restored.*" \
  --drop
```

*(Remove `--nsFrom`/`--nsTo` only when intentionally restoring in place.)*

---

## 4. Post-Restore Verification

1. Start `terravyn-api` — startup runs `ensure_indexes(...)` and `recover_stale_analyses(...)`.
2. Probe readiness:
   ```bash
   curl -fsSL https://<api-host>/health/ready
   ```
3. Verify document counts in `mongosh`:
   ```javascript
   ["analyses", "traces", "users", "analysis_jobs"].forEach((c) => {
     print(c, db.getCollection(c).countDocuments());
   });
   ```
4. Sign in with a test account and confirm past analyses, traces, and scores render cleanly.
5. Re-enable `terravyn-worker` and confirm queued jobs resume normally.
6. Test a full restore drill into staging **at least quarterly**.
