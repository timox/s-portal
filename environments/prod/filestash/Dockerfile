# Filestash construit depuis l'amont, avec le plugin de session du projet compilé dedans.
# L'éditeur publie une image, mais elle ne contient pas plg_security_sessionkill : un plugin Go
# est compilé dans le binaire (docs/02-deploiement/CONFORMITE-IMAGES.md, § 4).
#
# La référence amont est épinglée par son commit. Le tag de notre image est celui de la release.

# STEP 1 : construction du binaire
FROM golang:1.26-trixie AS builder
ARG FILESTASH_REF=88151d1da4a1ba2c6eba89fa5faf0e696725db54
# Go 1.26.11 refuse la forme `-l:lib<nom>.a` des `#cgo LDFLAGS` des plugins amont
# (plg_image_c, plg_image_light : libgif, libjpeg, libwebp, libraw...) avec
# « invalid flag in #cgo LDFLAGS » (CI depuis v3.38.2). Seule cette forme est
# autorisee, une archive statique designee par son nom de fichier, par la
# variable que Go prevoit pour ce cas.
ENV CGO_LDFLAGS_ALLOW='-l:lib[A-Za-z0-9_+-]+\.a'
WORKDIR /home/filestash/
RUN apt-get update > /dev/null && \
    apt-get install -y curl make > /dev/null 2>&1 && \
    apt-get install -y libjpeg-dev libtiff-dev libpng-dev libwebp-dev libraw-dev libheif-dev libgif-dev libvips-dev > /dev/null 2>&1 && \
    apt-get install -y libavcodec-dev libavdevice-dev libavfilter-dev libavformat-dev libswresample-dev libswscale-dev libavutil-dev > /dev/null 2>&1
RUN curl -fsSL "https://github.com/mickael-kerjean/filestash/archive/${FILESTASH_REF}.tar.gz" | tar xz --strip-components=1
COPY plugins/ server/plugin/
# Enregistrement du plugin dans la liste d'import des plugins amont ; l'échec du grep arrête la construction.
RUN sed -i '/plg_security_svg"/a\	_ "github.com/mickael-kerjean/filestash/server/plugin/plg_security_sessionkill"' server/plugin/index.go && \
    grep -q plg_security_sessionkill server/plugin/index.go
# L'archive amont n'a pas de .git : le generateur amont (git rev-parse HEAD) laisse BUILD_REF
# vide et la page d'index plante (BUILD_REF[0:7]). On pose le commit epingle.
RUN make init && \
    printf 'package env\n\nvar (\n    BUILD_REF = "%s"\n    BUILD_DATE = "%s"\n)\n' "${FILESTASH_REF}" "$(date +%Y%m%d)" > server/pkg/env/constants_generated.go && \
    make build

# STEP 2 : image d'exécution
FROM debian:trixie-slim
# Identifiant dedie de l'utilisateur du conteneur, hors des comptes de login de l'hote (le 1000 par
# defaut de useradd est celui du compte 'example'). Hors de la plage 64200 de guacd. Meme valeur que
# pomeguac_filestash_uid / _gid (roles/pomeguac_filestash/defaults/main.yml) : les deux bougent ensemble.
ARG FILESTASH_UID=1100
WORKDIR /app/
COPY --from=builder /home/filestash/dist/ .
RUN apt-get update > /dev/null && \
    apt-get install -y --no-install-recommends ca-certificates curl ffmpeg libbrotli1 poppler-utils && \
    groupadd -g ${FILESTASH_UID} filestash && \
    useradd -u ${FILESTASH_UID} -g filestash filestash && \
    mkdir -p /app/data/state/ && \
    chown -R filestash:filestash /app/ && \
    chmod 730 /app/filestash && \
    rm -rf /var/lib/apt/lists/* /tmp/*

USER filestash
CMD ["/app/filestash"]
EXPOSE 8334
