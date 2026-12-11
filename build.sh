#!/usr/bin/env bash
# Render build script. On the free plan there is no shell and no pre-deploy command,
# so everything that must run on each deploy happens here.
#
# Render "Build Command":  bash build.sh
#
# Optional, controlled by the RUN_R2_COPY environment variable in Render:
#   RUN_R2_COPY=dry  -> list the visitor uploads that would be copied from Cloudinary to R2
#   RUN_R2_COPY=1    -> copy them (files already in R2 are skipped; Cloudinary is never modified)
#   not set          -> skip the copy
# A failed copy is reported loudly but never fails the build.

set -o errexit
set -o pipefail

echo "==> Installing dependencies"
pip install -r requirements.txt

echo "==> Collecting static files"
python manage.py collectstatic --noinput

echo "==> Applying database migrations"
python manage.py migrate --noinput

case "${RUN_R2_COPY:-}" in
    1)   copy_args="";          copy_label="COPY" ;;
    dry) copy_args="--dry-run"; copy_label="DRY RUN (nothing uploaded)" ;;
    "")  echo "==> R2 copy skipped (RUN_R2_COPY is not set)"; exit 0 ;;
    *)   echo "==> R2 copy skipped: RUN_R2_COPY='${RUN_R2_COPY}' is not recognised (use 1 or dry)"; exit 0 ;;
esac

echo "==> Visitor uploads Cloudinary -> R2: ${copy_label}"
set +o errexit                      # from here on, nothing may fail the build
python manage.py migrate_user_uploads_to_r2 ${copy_args}
copy_status=$?

if [ "${copy_status}" -ne 0 ]; then
    echo ""
    echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
    echo "!!  R2 COPY FINISHED WITH ERRORS (exit code ${copy_status})"
    echo "!!  See the FAILED / MISSING lines above. The deploy continues anyway."
    echo "!!  Fix the cause, then redeploy with RUN_R2_COPY=1 (copied files are skipped)."
    echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
else
    echo "==> R2 ${copy_label} finished without errors"
fi
exit 0
