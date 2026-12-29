# Compilación local de la APK en mcserver

Regla de Francisco (28-12-2026): las APK de Vault Mobile se compilan
**en local en mcserver**, sin depender de la cuota de EAS cloud.
La firma sigue siendo la remota de EAS (misma clave que las versiones
publicadas, instalable encima); el token de Expo vive solo en el env
de mcserver (`~/.config/sistema-multiagente/env`), nunca en el repo
ni en el chat. Sin Pi y sin pagos.

## Herramientas (en home, sin sudo)

- Node 22 en `~/node94/bin` y `eas-cli` en `~/.local/bin`.
- JDK 17 (Temurin) en `~/android-tools/jdk17`.
- Android SDK en `~/android-sdk` con: `platform-tools`,
  `platforms;android-36`, `build-tools;36.0.0`,
  `ndk;27.1.12297006`, `cmake;3.30.5`.

Instalación desde cero (descargas gratuitas, reanudables con `curl -C -`):

```bash
mkdir -p ~/android-tools/dl && cd ~/android-tools/dl
curl -fL -C - -o jdk17.tar.gz \
  "https://api.adoptium.net/v3/binary/latest/17/ga/linux/x64/jdk/hotspot/normal/eclipse"
curl -fL -C - -o cmdtools.zip \
  "https://dl.google.com/android/repository/commandlinetools-linux-11076708_latest.zip"
mkdir -p ~/android-tools/jdk17 ~/android-sdk/cmdline-tools
tar xzf jdk17.tar.gz -C ~/android-tools/jdk17 --strip-components=1
python3 -m zipfile -e cmdtools.zip ~/android-tools/cmdtools-extract
mv ~/android-tools/cmdtools-extract/cmdline-tools ~/android-sdk/cmdline-tools/latest
export JAVA_HOME=$HOME/android-tools/jdk17
export ANDROID_HOME=$HOME/android-sdk ANDROID_SDK_ROOT=$HOME/android-sdk
export PATH=$JAVA_HOME/bin:$ANDROID_HOME/cmdline-tools/latest/bin:$ANDROID_HOME/platform-tools:$HOME/node94/bin:$HOME/.local/bin:$PATH
yes | sdkmanager --licenses
sdkmanager "platform-tools" "platforms;android-36" "build-tools;36.0.0" \
  "ndk;27.1.12297006" "cmake;3.30.5"
```

En mcserver la red es lenta (~150 kB/s observados el 28-12-2026):
la primera instalación y la primera compilación (Gradle + Maven)
tardan horas; las siguientes reutilizan `~/android-sdk` y la caché
de Gradle. Lanzar descargas largas con `nohup ... &` y log, para
que un corte de SSH no las mate.

## Publicar una versión

```bash
set -a; . ~/.config/sistema-multiagente/env; set +a   # tokens, sin imprimirlos
cd ~/sistema-multiagente/repos/vault_ingestor
python3 scripts/publicar_apk.py --fase todo --version X.Y.Z --local \
  --tarea-id N --confirmar --tmp-dir ~/tmp-apk
```

`--local` equivale a
`eas build --local -p android --profile preview --output <apk>`
en `vault_mobile/`. El script detecta JDK/SDK en home, verifica la
APK contra la anterior (paquete, versión, firma), publica la
GitHub Release `vX.Y.Z` con asset `vault-mobile-vX.Y.Z.apk`,
re-descarga el asset y comprueba tamaño/hash, y abre la PR de bump
sin fusionar (manual, condición 3).

## Retención de releases

Regla de Francisco (28-12-2026): conservar la última estable y la
anterior. Tras publicar y verificar una versión, se eliminan las
releases APK más antiguas de GitHub (release + asset; los tags git
se conservan). La fase `todo` lo aplica automáticamente con
`--confirmar`; también puede ejecutarse sola:

```bash
python3 scripts/publicar_apk.py --fase retencion --dry-run   # lista
python3 scripts/publicar_apk.py --fase retencion --confirmar # elimina
```
