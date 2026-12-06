FROM python:3.12-slim

# cairosvg needs the cairo runtime. The posters use three faces, each with
# one job (see canvas.py): Barlow Condensed for display type, Inter for
# sentences, IBM Plex Mono for anything tabular. Cairo resolves font families
# against whatever the host happens to have, and a silently substituted face
# shifts every width the layout measured (the deployed board once drew its
# route arrow through "London–LHR" because the container fell back to the
# wider DejaVu). DejaVu stays as the in-container fallback only.
#
# Debian packages Inter; Barlow Condensed and Plex Mono it does not, so the
# weights the posters use (cairo knows two: regular and bold) are fetched
# from the fonts' own repositories, pinned to a commit and checked against
# their hashes: an upstream change fails the build loudly instead of quietly
# changing the type on the frames.
#
# Local previews want the same three:
#   brew install --cask font-inter font-barlow-condensed font-ibm-plex-mono
ARG BARLOW=https://raw.githubusercontent.com/jpt/barlow/dc2940e2e04ef4ec96c07e23e0f02aefbddd343b/fonts/ttf
ARG PLEX=https://raw.githubusercontent.com/IBM/plex/ba3013d72a8419a22c758cc51c44e04ac7ea565b/packages/plex-mono/fonts/complete/ttf
RUN apt-get update && apt-get install -y --no-install-recommends \
        libcairo2 \
        fonts-inter \
        fonts-dejavu-core \
        fontconfig \
        ca-certificates \
        curl \
    && mkdir -p /usr/local/share/fonts/posters && cd /usr/local/share/fonts/posters \
    && curl -fsSL -O "${BARLOW}/BarlowCondensed-Bold.ttf" \
                  -O "${PLEX}/IBMPlexMono-Regular.ttf" \
                  -O "${PLEX}/IBMPlexMono-Bold.ttf" \
    && printf '%s  %s\n' \
        84b4ccb588c419b8236907d021101bd517d7a05b33d4f0d21ee57ea39f36c885 BarlowCondensed-Bold.ttf \
        7c6fbddca4b700be918f5f6183d9bd4464fa427fe435f0b480d77fe2bb8c5a43 IBMPlexMono-Regular.ttf \
        74e5eedcfa4596497d34e19023cabdabd3a8c852b903007a5654a59591a72ffb IBMPlexMono-Bold.ttf \
        | sha256sum -c - \
    && fc-cache -f \
    && apt-get purge -y --auto-remove curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY flightframe ./flightframe

ENV PYTHONUNBUFFERED=1 \
    DATA_DIR=/data \
    OUT_DIR=/out \
    CACHE_DIR=/cache

VOLUME ["/data", "/out", "/cache"]

ENTRYPOINT ["python", "-m", "flightframe.cli"]
CMD ["where"]
