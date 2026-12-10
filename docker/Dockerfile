# The builder runs on the build machine and cross-compiles: modernc.org/sqlite is pure Go, so the
# server needs no cgo and the same builder makes both linux/amd64 and linux/arm64 (most Synology
# and other NAS models, Raspberry Pi). The Go version matches CI (.github/workflows/tests.yml).
FROM --platform=$BUILDPLATFORM docker.io/library/golang:1.22.12-bookworm AS builder

ARG TARGETOS TARGETARCH
ENV CGO_ENABLED=0

WORKDIR /elichika/

COPY ./ ./

# Keep the accounts, the server data (installed mods included) and the settings in the /data
# volume. The patterns match the exact expressions so that nothing else is rewritten, and the
# grep fails the build if a pattern stops matching.
RUN sed -i -e 's|RootPath + "userdata.db"|"/data/userdata.db"|' \
           -e 's|RootPath + "serverdata.db"|"/data/serverdata.db"|' \
           -e 's|DataPath("config.json")|"/data/config.json"|' config/config.go && \
    sed -i -e 's|DataPath("config.json")|"/data/config.json"|' config/runtime.go && \
    grep -q '"/data/userdata.db"' config/config.go && \
    grep -q '"/data/serverdata.db"' config/config.go && \
    grep -q '"/data/config.json"' config/config.go && \
    grep -q '"/data/config.json"' config/runtime.go

RUN GOOS=$TARGETOS GOARCH=$TARGETARCH go build -o elichika .

# Not currently possible - elichika uses too much ram
#RUN rm -rf assets/ && git clone https://github.com/tagundo/harasho assets --depth 1

#RUN ./elichika init

## Second - sort stuff idk

FROM --platform=$TARGETPLATFORM docker.io/library/debian:bookworm-slim

ARG TARGETPLATFORM

RUN mkdir -p /root/elichika/
COPY --from=builder /elichika/elichika /root/elichika/elichika

RUN mkdir -p /data/

RUN apt update && apt install git -y

WORKDIR /root/elichika/

# The asset repository, which is a submodule of this repo (see .gitmodules). This used to
# clone arina999999997/harasho, the upstream one, so a Docker build silently ran on
# upstream's master data and got none of this fork's, including the lesson drop tables.
#
# It takes the tip of the default branch rather than the commit .gitmodules pins, because
# the pin lives in the git index and the runtime stage has no checkout to read it from.
# That is the pre-existing behaviour; keep the two in step when bumping the submodule.
#
# Not recursive, and modtools is not fetched: assets/package/* and modtools/ are only read
# by the python tools (adminui, elichika_utility.sh), and this image ships neither. The
# server itself never touches them, so pulling them would add ~45MB of dead weight.
RUN git clone https://github.com/tagundo/harasho assets --depth 1

#COPY --from=builder /elichika/assets/ /root/elichika/assets/

COPY --from=builder /elichika/webui/ /root/elichika/webui/
RUN rm -rf webui/*.go && rm -rf webui/*/*.go

COPY --from=builder /elichika/publickey.pem /root/elichika/publickey.pem
COPY --from=builder /elichika/privatekey.pem /root/elichika/privatekey.pem

ARG folder="server init jsons"
COPY --from=builder /elichika/${folder}/ /root/elichika/${folder}/

ENTRYPOINT ["/root/elichika/elichika", "rebuild_assets", "keep_alive"]
