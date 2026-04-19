#!/bin/bash

# -e: exit on error
# -u: treat unset variables as error
# -o pipefail: propagate errors in pipelines
set -euo pipefail

# Paths and deploy target
APP_DIR="PATH"
LOG_DIR="PATH"
TIMESTAMP=$(date +"%Y%m%d_%H%M%S")
LOG_FILE="$LOG_DIR/deploy_$TIMESTAMP.log"

BRANCH="main"

SERVICES=[]

mkdir -p "$LOG_DIR"
exec > >(tee -a "$LOG_FILE") 2>&1

echo "===== START DEPLOY: $TIMESTAMP ====="
echo "Running as: $(whoami)"
echo "PATH: $PATH"

cd "$APP_DIR"

echo "=== SAVE CURRENT COMMIT ==="
CURRENT_COMMIT=$(git rev-parse HEAD)
echo "Current commit: $CURRENT_COMMIT"

# Optional database backup (uncomment and set db name as needed)
#echo "=== BACKUP DB ==="
#pg_dump dbname > "$APP_DIR/backup_$TIMESTAMP.sql" || echo "Backup failed, continuing..."

echo "=== PULL CODE ($BRANCH) ==="
git fetch origin
git checkout "$BRANCH"
git pull origin "$BRANCH"

NEW_COMMIT=$(git rev-parse HEAD)
echo "New commit: $NEW_COMMIT"

echo "=== ACTIVATE VENV ==="
source .venv/bin/activate

# Optional: pip install -r requirements.txt

echo "=== RUN MIGRATIONS ==="
MIGRATE_LOG=$(mktemp)
set +e
python manage.py migrate 2>&1 | tee "$MIGRATE_LOG"
MIGRATE_EXIT=${PIPESTATUS[0]}
set -e

if [ "$MIGRATE_EXIT" -ne 0 ]; then
    if grep -q "Conflicting migrations detected" "$MIGRATE_LOG"; then
        echo "Detected conflicting migrations; running makemigrations --merge..."
        python manage.py makemigrations --merge --noinput
        echo "=== RETRY MIGRATIONS AFTER MERGE ==="
        python manage.py migrate
    else
        echo "Migrate failed (non-conflict error)."
        rm -f "$MIGRATE_LOG"
        exit "$MIGRATE_EXIT"
    fi
elif grep -q "have changes that are not yet reflected in a migration" "$MIGRATE_LOG"; then
    echo "Model changes without migrations; running makemigrations..."
    python manage.py makemigrations --noinput
    echo "=== RETRY MIGRATIONS AFTER MAKEMIGRATIONS ==="
    python manage.py migrate
fi

rm -f "$MIGRATE_LOG"

echo "=== COLLECT STATIC ==="
python manage.py collectstatic --noinput

echo "=== RESTART SERVICES ==="
for svc in "${SERVICES[@]}"; do
    echo "Restarting $svc..."
    /usr/bin/sudo -n /usr/bin/systemctl restart "$svc"
done

echo "=== CHECK SERVICE STATUS ==="
ROLLBACK=false

for svc in "${SERVICES[@]}"; do
    if /usr/bin/systemctl is-active --quiet "$svc"; then
        echo "OK: $svc is running"
    else
        echo "FAIL: $svc is not active; starting rollback"
        ROLLBACK=true
        break
    fi
done

if [ "$ROLLBACK" = true ]; then
    echo "=== ROLLBACK TO PREVIOUS VERSION ==="

    git reset --hard "$CURRENT_COMMIT"

    source .venv/bin/activate

    python manage.py migrate || echo "Warning: migrate failed during rollback"
    python manage.py collectstatic --noinput || true

    for svc in "${SERVICES[@]}"; do
        echo "Rollback restart $svc..."
        /usr/bin/sudo -n /usr/bin/systemctl restart "$svc"
    done

    echo "DEPLOY FAILED; ROLLED BACK"
    exit 1
fi

echo "===== DEPLOY SUCCESS ====="
echo "Log file: $LOG_FILE"
