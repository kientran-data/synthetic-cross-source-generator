ARG MINIO_MC_IMAGE=minio/minio:RELEASE.2024-05-28T17-19-04Z
FROM ${MINIO_MC_IMAGE}

COPY init.sh /usr/local/bin/storage-init.sh
RUN chmod 0555 /usr/local/bin/storage-init.sh

ENTRYPOINT ["/bin/sh", "/usr/local/bin/storage-init.sh"]
