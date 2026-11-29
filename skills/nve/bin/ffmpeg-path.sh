# Sourced by nve and nve-setup (ADR 053). Homebrew's `ffmpeg` formula has no libass since 9.0; the
# `ffmpeg-full` formula has it but is keg-only, i.e. not on PATH. When it is installed, put it first on
# PATH so nve and everything it starts (HyperFrames too) use it. NVE_FFMPEG_DIR names another folder.
nve_ffmpeg_path() {
  local d
  for d in "${NVE_FFMPEG_DIR:-}" /opt/homebrew/opt/ffmpeg-full/bin /usr/local/opt/ffmpeg-full/bin; do
    if [ -n "$d" ] && [ -x "$d/ffmpeg" ]; then
      case ":$PATH:" in *":$d:"*) ;; *) PATH="$d:$PATH"; export PATH ;; esac
      return 0
    fi
  done
  return 1
}
