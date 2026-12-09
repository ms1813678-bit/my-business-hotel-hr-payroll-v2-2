#!/bin/sh
# Local synthetic demo only. Both values come from your environment so that no
# credential is ever stored in this repository.
: "${PACK_DEMO_PASSWORD:?export PACK_DEMO_PASSWORD to the demo-only password for the synthetic pack accounts}"
: "${PACK_SESSION_SECRET:?export PACK_SESSION_SECRET to at least 32 characters; it only guards a throwaway local database}"
export DATABASE_URL='postgresql+psycopg://postgres@127.0.0.1:5433/hotel'
export SESSION_SECRET="$PACK_SESSION_SECRET"
export PATH=/tmp/v311/bin:$PATH
