#!/bin/bash
# Media widget layout: which displays show the song / artist inline.
#
# The MacBook's built-in screen is too narrow for the full Now Playing pill, so there
# it's compact (artwork + equalizer; title/artist in a hover popup). External displays
# and the Mac Studio keep the full widget. One set of items serves every display:
# media.title / media.artist are associated only with the "full" displays, and
# media.anchor (the popup's host) only with the built-in one.
#
# Writes /tmp/sketchybar_media_layout, read by plugins/media.sh and media_hover.sh:
#   FULL=<comma list of arrangement-ids | all | empty = compact everywhere>
#   BUILTIN=<arrangement-id of the built-in display | empty>
#
# Run by items/media.sh before the watcher starts, and on display_change (which also
# fires on every focus move between displays — so it exits early unless the display
# set changed). Stock bash 3.2.

STATE=/tmp/sketchybar_media_layout
SIG_FILE=/tmp/sketchybar_media_layout.sig
LOCK=/tmp/sketchybar_media_layout.lock

[ "$SENDER" = forced ] && exit 0      # config load runs it explicitly, in order

# One run at a time; a lock orphaned by a hard kill is reaped (real runs take <1s)
if ! mkdir "$LOCK" 2>/dev/null; then
  age=$(( $(date +%s) - $(stat -f %m "$LOCK" 2>/dev/null || date +%s) ))
  [ "$age" -gt 10 ] || exit 0
  rm -rf "$LOCK"; mkdir "$LOCK" 2>/dev/null || exit 0
fi
trap 'rm -rf "$LOCK"' EXIT

write_state() { printf 'FULL=%s\nBUILTIN=%s\n' "$1" "$2" > "$STATE.tmp" && mv "$STATE.tmp" "$STATE"; }

# Mac Studio: full everywhere, associations untouched (all displays)
if [[ "$(scutil --get ComputerName 2>/dev/null)" == *"Studio"* ]]; then
  write_state all ""; exit 0
fi

displays=$(sketchybar --query displays 2>/dev/null)
sig=$(printf '%s' "$displays" | jq -c '[.[] | [."arrangement-id", .DirectDisplayID]]' 2>/dev/null)
[ -n "$sig" ] || exit 0
# Same display set as last time (and state still there): nothing to do
[ "$SENDER" = display_change ] && [ -f "$STATE" ] && [ "$sig" = "$(cat "$SIG_FILE" 2>/dev/null)" ] && exit 0

# Built-in panel's CoreGraphics ID (same lookup as display_watcher.sh), alarm-bounded.
# Lookup failed → compact everywhere (never risk the overlap). Lid closed → no internal
# panel in the report → every display is external, all full.
profile=$(perl -e 'alarm 5; exec @ARGV' system_profiler SPDisplaysDataType -json 2>/dev/null)
cg_id=$(printf '%s' "$profile" | jq -r \
  '[.SPDisplaysDataType[].spdisplays_ndrvs[]?
    | select(.spdisplays_connection_type == "spdisplays_internal")
    | ._spdisplays_displayID][0] // empty' 2>/dev/null) || { write_state "" ""; exit 0; }
[ -n "$profile" ] || { write_state "" ""; exit 0; }
builtin=""
case "$cg_id" in
  ''|*[!0-9]*) ;;
  *) builtin=$(printf '%s' "$displays" | jq -r --argjson id "$cg_id" \
       '[.[] | select(.DirectDisplayID == $id)][0]."arrangement-id" // empty') ;;
esac
full=$(printf '%s' "$displays" | jq -r --arg b "$builtin" \
  '[.[] | ."arrangement-id" | tostring | select(. != $b)] | join(",")')

# Inline text follows the widget's visibility on the full displays; hidden when there are none
widget=$(sketchybar --query media_bracket 2>/dev/null | jq -r '.geometry.drawing')
args=()
if [ -n "$full" ]; then
  for item in media.title media.artist; do
    args+=(--set "$item" associated_display="$full" drawing="${widget:-off}")
  done
else
  args+=(--set media.title drawing=off --set media.artist drawing=off)
fi
if [ -n "$builtin" ]; then
  args+=(--set media.anchor associated_display="$builtin")
else
  args+=(--set media.anchor popup.drawing=off)
fi
sketchybar "${args[@]}" || exit 0

write_state "$full" "$builtin"
printf '%s' "$sig" > "$SIG_FILE"
