# Docker image of the SNAP -> StaMPS pipeline: ESA SNAP 14, the tested conda environment
# (conda-linux-64.lock + pip-requirements.lock), the StaMPS C++ tools and this repository's
# code. Built, tested and pushed to the GitHub container registry by
# .github/workflows/docker-image.yml; README.md ("Docker image") explains how to run it and
# what the image contains (licences and sources of SNAP and StaMPS).
#
# The base image ships micromamba, a small conda installer. The environment is installed
# from the lock files (exact builds of the environment that ran the whole-Vienna run), not
# solved from environment.yml: a fresh solve picks up new conda-forge releases.
FROM mambaorg/micromamba:2.0.5

# 1. System packages and folders (as root).
#    - git: scripts/install_stamps_tools.sh fetches StaMPS with git, and versions.json
#      records the commit of that checkout at run time
#    - curl: downloads the SNAP installer and SNAP's EGM96 grid during the build
#    - libgfortran5, fontconfig, libfreetype6: native libraries SNAP's Java runtime loads
#      (jblas maths; fonts, which Java needs even without a display)
USER root
RUN apt-get update && \
    apt-get install -y --no-install-recommends ca-certificates curl git libgfortran5 fontconfig libfreetype6 && \
    rm -rf /var/lib/apt/lists/* && \
    mkdir -p /opt/esa-snap /opt/snap-auxdata /app && \
    chown $MAMBA_USER:$MAMBA_USER /opt/esa-snap /opt/snap-auxdata /app

# 2. ESA SNAP 14 with the Sentinel toolboxes, unattended, into /opt/esa-snap (as in README
#    "Installation"), as the user the pipeline runs as. Without "--update-all", so every
#    build gets exactly SNAP 14.0.0. `gpt -h` checks that the installation starts.
#    SNAP's EGM96 geoid grid goes into the image as well: dem_crop.py copies it into the
#    SNAP user folder of each run (SNAP_STAMPS_EGM96_GRID below), so no run downloads it.
USER $MAMBA_USER
ARG SNAP_INSTALLER=esa-snap_sentinel_linux-14.0.0.sh
ARG SNAP_INSTALLER_URL=https://download.esa.int/step/snap/14.0/installers/esa-snap_sentinel_linux-14.0.0.sh
ARG EGM96_GRID_URL=https://step.esa.int/auxdata/dem/egm96/ww15mgh_b.zip
RUN curl -fsSL --retry 3 -o /tmp/$SNAP_INSTALLER "$SNAP_INSTALLER_URL" && \
    bash /tmp/$SNAP_INSTALLER -q -dir /opt/esa-snap && \
    rm /tmp/$SNAP_INSTALLER && \
    /opt/esa-snap/bin/gpt -h > /dev/null && \
    curl -fsSL --retry 3 -o /opt/snap-auxdata/ww15mgh_b.zip "$EGM96_GRID_URL"

# 3. The conda environment, into the image's base env (the layout micromamba-docker
#    recommends): first the conda packages of the lock file, then the pip packages with
#    --no-deps, so pip resolves nothing and installs exactly the tested versions (as in
#    the tested environment, pip's pandas 2.3.3 replaces conda's pandas 3.1.2). The licence
#    files of all conda packages are kept in share/licenses/conda-packages/ before the
#    package cache is removed: the image contains GPL software, and its licence texts
#    must ship with it.
COPY --chown=$MAMBA_USER:$MAMBA_USER conda-linux-64.lock pip-requirements.lock /tmp/
RUN micromamba install --yes --name base --file /tmp/conda-linux-64.lock && \
    mkdir -p /opt/conda/share/licenses/conda-packages && \
    for licenses in /opt/conda/pkgs/*/info/licenses; do \
        [ -d "$licenses" ] || continue; \
        package=$(basename "$(dirname "$(dirname "$licenses")")"); \
        cp -r "$licenses" "/opt/conda/share/licenses/conda-packages/$package"; \
    done && \
    micromamba clean --all --yes

# Activate the env in the following RUN commands.
ARG MAMBA_DOCKERFILE_ACTIVATE=1
RUN pip install --no-cache-dir --no-deps -r /tmp/pip-requirements.lock

# 4. The StaMPS C++ tools: the same script as a local install. It fetches StaMPS at its
#    pinned commit into /app/third_party/StaMPS, patches and builds the tools with the
#    compilers of the environment. The patched source stays in the image (GPL-3.0).
WORKDIR /app
COPY --chown=$MAMBA_USER:$MAMBA_USER scripts /app/scripts
RUN bash scripts/install_stamps_tools.sh

# 5. This pipeline. The tests run during the build, so a broken image is never pushed.
COPY --chown=$MAMBA_USER:$MAMBA_USER snap_stamps /app/snap_stamps
COPY --chown=$MAMBA_USER:$MAMBA_USER config /app/config
COPY --chown=$MAMBA_USER:$MAMBA_USER tests /app/tests
COPY --chown=$MAMBA_USER:$MAMBA_USER README.md CITATION.cff environment.yml /app/
RUN python -m pytest -q -p no:cacheprovider tests

# The image has no .git folder: the commit it was built from is passed in by the workflow
# and recorded in <work_dir>/logs/versions.json (see snap_stamps/versions.py).
ARG GIT_COMMIT=""
# PYTHONPATH: `python -m snap_stamps` works from any working directory.
# Agg: no display in a container. The cache folders are in /tmp because a container
# started with --user <your uid> may have no writable home folder.
# In a config, snap.gpt is /opt/esa-snap/bin/gpt.
ENV SNAP_STAMPS_COMMIT=$GIT_COMMIT \
    SNAP_STAMPS_EGM96_GRID=/opt/snap-auxdata/ww15mgh_b.zip \
    PATH=/opt/esa-snap/bin:$PATH \
    PYTHONPATH=/app \
    MPLBACKEND=Agg \
    MPLCONFIGDIR=/tmp/matplotlib \
    XDG_CACHE_HOME=/tmp/cache

# micromamba's entrypoint activates the env, then runs the pipeline's command line.
ENTRYPOINT ["/usr/local/bin/_entrypoint.sh", "python", "-m", "snap_stamps"]
CMD ["--help"]
