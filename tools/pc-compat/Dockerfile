FROM debian:bookworm-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c

RUN dpkg --add-architecture i386 && apt-get update && \
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      wine wine32:i386 wine64 fonts-wine fonts-ipafont-gothic fonts-ipafont-mincho \
      fonts-liberation locales libgl1-mesa-dri libgl1-mesa-dri:i386 \
      libgl1 libgl1:i386 libasound2-plugins libasound2-plugins:i386 \
      xvfb xauth xdotool python3 python3-pil && \
    echo 'ja_JP.UTF-8 UTF-8' > /etc/locale.gen && locale-gen && \
    rm -rf /var/lib/apt/lists/* && useradd -m -u 1000 tester

USER tester
WORKDIR /home/tester
ENV LANG=ja_JP.UTF-8 LC_ALL=ja_JP.UTF-8 WINEPREFIX=/home/tester/.wine \
    WINEDLLOVERRIDES=mscoree,mshtml= WINEDEBUG=-all,err+all,warn+module \
    LIBGL_ALWAYS_SOFTWARE=1 SDL_AUDIODRIVER=dummy
RUN printf 'pcm.!default { type null }\n' > .asoundrc && \
    xvfb-run -a sh -ec 'wineboot --init && wineserver -w && python3 -c "from PIL import ImageGrab; ImageGrab.grab()"'
COPY guest.py /opt/guest.py
ENTRYPOINT ["xvfb-run","-a","-s","-screen 0 1280x720x24 -nolisten tcp","python3","/opt/guest.py"]
