#!/bin/sh
set -e

echo "Starting Celery worker..."
exec celery -A config worker --loglevel=info --autoscale=4,1 -E
