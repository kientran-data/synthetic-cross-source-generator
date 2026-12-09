#!/bin/sh
# One-shot idempotent MinIO bucket, private-policy, and restricted-user initializer.
# Never prints secrets, never deletes buckets/objects, never rotates existing passwords.
set -eu

: "${S3_ENDPOINT_URL:?Missing S3_ENDPOINT_URL}"
: "${S3_ADMIN_ACCESS_KEY:?Missing S3_ADMIN_ACCESS_KEY}"
: "${S3_ADMIN_SECRET_KEY:?Missing S3_ADMIN_SECRET_KEY}"
: "${S3_UPLOADER_ACCESS_KEY:?Missing S3_UPLOADER_ACCESS_KEY}"
: "${S3_UPLOADER_SECRET_KEY:?Missing S3_UPLOADER_SECRET_KEY}"
: "${S3_READER_ACCESS_KEY:?Missing S3_READER_ACCESS_KEY}"
: "${S3_READER_SECRET_KEY:?Missing S3_READER_SECRET_KEY}"

S3_TELECOM_BUCKET="${S3_TELECOM_BUCKET:-telecom-batches}"
S3_VEHICLE_BUCKET="${S3_VEHICLE_BUCKET:-vehicle-batches}"
MAX_RETRIES="${STORAGE_INIT_MAX_RETRIES:-20}"
RETRY_DELAY="${STORAGE_INIT_RETRY_DELAY_SECONDS:-2}"

export MC_CONFIG_DIR="/tmp/mc"
mkdir -p "${MC_CONFIG_DIR}"

if [ "${S3_UPLOADER_ACCESS_KEY}" = "${S3_READER_ACCESS_KEY}" ] || \
   [ "${S3_UPLOADER_ACCESS_KEY}" = "${S3_ADMIN_ACCESS_KEY}" ] || \
   [ "${S3_READER_ACCESS_KEY}" = "${S3_ADMIN_ACCESS_KEY}" ]; then
  echo "ERROR [storage_initializer] Admin, uploader, and reader access keys must be distinct" >&2
  exit 2
fi

echo "INFO [storage_initializer] Waiting for object storage readiness (max_retries=${MAX_RETRIES})"
attempt=1
ready=0
while [ "${attempt}" -le "${MAX_RETRIES}" ]; do
  if mc --quiet alias set local "${S3_ENDPOINT_URL}" "${S3_ADMIN_ACCESS_KEY}" "${S3_ADMIN_SECRET_KEY}" >/dev/null 2>&1 \
     && mc --quiet ready local >/dev/null 2>&1; then
    ready=1
    echo "INFO [storage_initializer] Object storage ready on attempt ${attempt}/${MAX_RETRIES}"
    break
  fi
  echo "WARN [storage_initializer] Object storage not ready (attempt ${attempt}/${MAX_RETRIES})"
  attempt=$((attempt + 1))
  sleep "${RETRY_DELAY}"
done

if [ "${ready}" -ne 1 ]; then
  echo "ERROR [storage_initializer] Object storage remained unavailable after ${MAX_RETRIES} attempts" >&2
  exit 1
fi

# 1. Create required private buckets idempotently and enforce anonymous=none
for bucket in "${S3_TELECOM_BUCKET}" "${S3_VEHICLE_BUCKET}"; do
  mc --quiet mb --ignore-existing "local/${bucket}" >/dev/null
  mc --quiet anonymous set none "local/${bucket}" >/dev/null
  echo "INFO [storage_initializer] Ensured private bucket: ${bucket}"
done

# 2. Write scoped IAM policies to /tmp (never exposes DeleteObject or admin privileges)
UPLOADER_POLICY="/tmp/batch-uploader-policy.json"
READER_POLICY="/tmp/batch-reader-policy.json"

cat > "${UPLOADER_POLICY}" <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["s3:ListBucket"],
      "Resource": [
        "arn:aws:s3:::${S3_TELECOM_BUCKET}",
        "arn:aws:s3:::${S3_VEHICLE_BUCKET}"
      ]
    },
    {
      "Effect": "Allow",
      "Action": [
        "s3:PutObject",
        "s3:GetObject",
        "s3:AbortMultipartUpload",
        "s3:ListMultipartUploadParts"
      ],
      "Resource": [
        "arn:aws:s3:::${S3_TELECOM_BUCKET}/batches/*",
        "arn:aws:s3:::${S3_TELECOM_BUCKET}/manifests/*",
        "arn:aws:s3:::${S3_VEHICLE_BUCKET}/batches/*",
        "arn:aws:s3:::${S3_VEHICLE_BUCKET}/manifests/*"
      ]
    }
  ]
}
EOF

cat > "${READER_POLICY}" <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["s3:ListBucket"],
      "Resource": [
        "arn:aws:s3:::${S3_TELECOM_BUCKET}",
        "arn:aws:s3:::${S3_VEHICLE_BUCKET}"
      ]
    },
    {
      "Effect": "Allow",
      "Action": ["s3:GetObject"],
      "Resource": [
        "arn:aws:s3:::${S3_TELECOM_BUCKET}/batches/*",
        "arn:aws:s3:::${S3_TELECOM_BUCKET}/manifests/*",
        "arn:aws:s3:::${S3_VEHICLE_BUCKET}/batches/*",
        "arn:aws:s3:::${S3_VEHICLE_BUCKET}/manifests/*"
      ]
    }
  ]
}
EOF

mc --quiet admin policy create local batch-uploader-policy "${UPLOADER_POLICY}" >/dev/null
mc --quiet admin policy create local batch-reader-policy "${READER_POLICY}" >/dev/null
echo "INFO [storage_initializer] Applied least-privilege IAM policies (batch-uploader-policy, batch-reader-policy)"

# 3. Create restricted IAM users ONLY if missing (never rotate existing passwords automatically)
if mc --quiet admin user info local "${S3_UPLOADER_ACCESS_KEY}" >/dev/null 2>&1; then
  echo "INFO [storage_initializer] Uploader user already exists; preserving existing credentials"
else
  mc --quiet admin user add local "${S3_UPLOADER_ACCESS_KEY}" "${S3_UPLOADER_SECRET_KEY}" >/dev/null
  echo "INFO [storage_initializer] Created restricted uploader user"
fi

if mc --quiet admin user info local "${S3_READER_ACCESS_KEY}" >/dev/null 2>&1; then
  echo "INFO [storage_initializer] Reader user already exists; preserving existing credentials"
else
  mc --quiet admin user add local "${S3_READER_ACCESS_KEY}" "${S3_READER_SECRET_KEY}" >/dev/null
  echo "INFO [storage_initializer] Created restricted reader user"
fi

# 4. Attach least-privilege policies idempotently
mc --quiet admin policy attach local batch-uploader-policy --user "${S3_UPLOADER_ACCESS_KEY}" >/dev/null 2>&1 || true
mc --quiet admin policy attach local batch-reader-policy --user "${S3_READER_ACCESS_KEY}" >/dev/null 2>&1 || true

# 5. Verify bucket existence and private anonymous policy
for bucket in "${S3_TELECOM_BUCKET}" "${S3_VEHICLE_BUCKET}"; do
  mc --quiet ls "local/${bucket}" >/dev/null
  anon_state="$(mc --quiet anonymous get "local/${bucket}" 2>&1 || true)"
  anon_json="$(mc --quiet anonymous get-json "local/${bucket}" 2>&1 | tr -d '[:space:]' || true)"
  case "${anon_state}" in
    *private*|*none*) ;;
    *)
      echo "ERROR [storage_initializer] Bucket ${bucket} is not strictly private (anonymous policy check failed)" >&2
      exit 1
      ;;
  esac
  if [ "${anon_json}" != "{}" ]; then
    echo "ERROR [storage_initializer] Bucket ${bucket} has a non-empty anonymous policy JSON" >&2
    exit 1
  fi
done

rm -f "${UPLOADER_POLICY}" "${READER_POLICY}"
echo "INFO [storage_initializer] Storage initialization and verification completed successfully"
exit 0
