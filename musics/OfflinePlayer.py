
# ============================================================
# COLAB: Progressive YouTube Playlist Downloader + Gradio Player
#
# Flow:
#   Download #1 -> play #1
#   Download #2 while #1 is playing
#   #1 ends -> automatically play #2
#   Download #3 while #2 is playing
#   etc.
# ============================================================

!pip -q install -U yt-dlp gradio
!apt-get -qq update
!apt-get -qq install -y ffmpeg

import os
import glob
import time
import threading
import subprocess
import gradio as gr

# ------------------------------------------------------------
# SETTINGS
# ------------------------------------------------------------

PLAYLIST_URL = input("Paste YouTube playlist URL: ").strip()

MUSIC_DIR = "/content/music"
os.makedirs(MUSIC_DIR, exist_ok=True)

# How many songs should be kept downloaded ahead of playback
DOWNLOAD_AHEAD = 1

# ------------------------------------------------------------
# Get playlist information
# ------------------------------------------------------------

print("\nReading playlist...")

info_cmd = [
    "yt-dlp",
    "--flat-playlist",
    "--dump-single-json",
    PLAYLIST_URL
]

info = subprocess.run(
    info_cmd,
    capture_output=True,
    text=True
)

if info.returncode != 0:
    print(info.stderr)
    raise RuntimeError("Could not read playlist.")

import json

playlist_info = json.loads(info.stdout)
entries = playlist_info.get("entries", [])

entries = [e for e in entries if e]

print(f"Playlist contains approximately {len(entries)} tracks.")

# ------------------------------------------------------------
# State
# ------------------------------------------------------------

downloaded = []
download_lock = threading.Lock()

download_complete = False
stop_downloader = False


# ------------------------------------------------------------
# Download one song
# ------------------------------------------------------------

def download_song(position):

    output_template = (
        f"{MUSIC_DIR}/"
        f"{position:03d} - %(title)s.%(ext)s"
    )

    entry = entries[position - 1]

    # Use the playlist entry URL when available
    video_url = entry.get("url")

    if not video_url:
        video_id = entry.get("id")
        video_url = f"https://www.youtube.com/watch?v={video_id}"

    print(f"\n⬇️ Downloading #{position}...")

    cmd = [
        "yt-dlp",
        "-x",
        "--audio-format", "mp3",
        "--audio-quality", "192K",
        "--no-playlist",
        "--ignore-errors",
        "-o", output_template,
        video_url
    ]

    result = subprocess.run(cmd)

    if result.returncode != 0:
        print(f"⚠️ Could not download #{position}")
        return None

    files = glob.glob(
        f"{MUSIC_DIR}/{position:03d} - *.mp3"
    )

    if not files:
        print(f"⚠️ Download finished but file not found: #{position}")
        return None

    filename = files[0]

    with download_lock:
        if filename not in downloaded:
            downloaded.append(filename)
            downloaded.sort()

    print(f"✅ Downloaded #{position}: {os.path.basename(filename)}")

    return filename


# ------------------------------------------------------------
# Background downloader
# ------------------------------------------------------------

def downloader():

    global download_complete

    for position in range(1, len(entries) + 1):

        if stop_downloader:
            break

        # Download the next track
        download_song(position)

    download_complete = True

    print("\n🎉 Playlist downloading finished.")


# ------------------------------------------------------------
# Download FIRST song before starting player
# ------------------------------------------------------------

print("\nPreparing first song...")

first_song = None

while first_song is None:

    first_song = download_song(1)

    if first_song is None:
        time.sleep(2)

if first_song:
    print("\n▶️ First song ready!")

# ------------------------------------------------------------
# Start background downloader.
#
# Song #1 is already downloaded.
# While #1 plays, #2 is downloaded.
# ------------------------------------------------------------

downloader_thread = threading.Thread(
    target=downloader,
    daemon=True
)

downloader_thread.start()


# ------------------------------------------------------------
# Helper functions
# ------------------------------------------------------------

def get_downloaded():

    with download_lock:
        return list(downloaded)


def song_name(path):

    if not path:
        return ""

    return os.path.basename(path).rsplit(".", 1)[0]


# ------------------------------------------------------------
# Wait for next downloaded song
# ------------------------------------------------------------

def get_next_song(current_index):

    next_index = current_index + 1

    # Wait until the next song has been downloaded.
    #
    # Normally this won't happen because the downloader
    # should be one song ahead.
    while True:

        with download_lock:
            available = list(downloaded)

        if next_index < len(available):
            return (
                next_index,
                available[next_index],
                f"🎵 {song_name(available[next_index])}"
            )

        # Playlist completely finished
        if download_complete:
            if next_index < len(available):
                return (
                    next_index,
                    available[next_index],
                    f"🎵 {song_name(available[next_index])}"
                )

            return (
                current_index,
                None,
                "🏁 Playlist finished"
            )

        time.sleep(0.5)


# ------------------------------------------------------------
# Get playlist for UI
# ------------------------------------------------------------

def playlist_choices():

    with download_lock:
        files = list(downloaded)

    return [
        (f"{i+1:03d} — {song_name(path)}", i)
        for i, path in enumerate(files)
    ]


# ------------------------------------------------------------
# Select song manually
# ------------------------------------------------------------

def select_song(index):

    with download_lock:
        files = list(downloaded)

    index = int(index)

    if index < 0 or index >= len(files):
        return None, "Song not downloaded yet."

    return (
        files[index],
        f"🎵 {song_name(files[index])}"
    )


# ------------------------------------------------------------
# Gradio UI
# ------------------------------------------------------------

with gr.Blocks(
    title="Progressive Playlist Player",
    theme=gr.themes.Soft()
) as app:

    gr.Markdown(
        """
        # 🎵 Progressive Playlist Player

        **The next song downloads while the current song plays.**

        `Download → Play → Download next → Auto play`
        """
    )

    current_index = gr.State(0)

    with gr.Row():

        with gr.Column(scale=3):

            player = gr.Audio(
                value=first_song,
                type="filepath",
                label="Now Playing",
                autoplay=True
            )

            now_playing = gr.Markdown(
                f"### 🎵 {song_name(first_song)}"
            )

        with gr.Column(scale=2):

            playlist = gr.Dropdown(
                choices=[
                    ("001 — " + song_name(first_song), 0)
                ],
                value=0,
                label="Downloaded Songs"
            )

    with gr.Row():

        previous_button = gr.Button("⏮ Previous")

        next_button = gr.Button(
            "Next ⏭",
            variant="primary"
        )

    status = gr.Markdown(
        "⬇️ Downloading next song in background..."
    )


    # --------------------------------------------------------
    # Manual playlist selection
    # --------------------------------------------------------

    def manual_select(index):

        index = int(index)

        with download_lock:
            files = list(downloaded)

        if index >= len(files):
            return None, "Not downloaded yet."

        return (
            files[index],
            f"🎵 {song_name(files[index])}"
        )

    playlist.change(
        manual_select,
        inputs=playlist,
        outputs=[player, now_playing]
    )


    # --------------------------------------------------------
    # NEXT
    # --------------------------------------------------------

    def next_click(index):

        result = get_next_song(int(index))

        new_index, path, title = result

        if path is None:
            return (
                new_index,
                None,
                title,
                gr.update()
            )

        choices = playlist_choices()

        return (
            new_index,
            path,
            title,
            gr.update(
                choices=choices,
                value=new_index
            )
        )

    next_button.click(
        next_click,
        inputs=current_index,
        outputs=[
            current_index,
            player,
            now_playing,
            playlist
        ]
    )


    # --------------------------------------------------------
    # PREVIOUS
    # --------------------------------------------------------

    def previous_click(index):

        index = int(index)

        with download_lock:
            files = list(downloaded)

        if index <= 0:
            index = 0
        else:
            index -= 1

        if not files:
            return index, None, "No songs"

        return (
            index,
            files[index],
            f"🎵 {song_name(files[index])}"
        )

    previous_button.click(
        previous_click,
        inputs=current_index,
        outputs=[
            current_index,
            player,
            now_playing
        ]
    )


    # --------------------------------------------------------
    # Refresh downloaded-song list
    # --------------------------------------------------------

    def refresh_playlist():

        choices = playlist_choices()

        if choices:
            return gr.update(choices=choices)

        return gr.update()


    timer = gr.Timer(2)

    timer.tick(
        refresh_playlist,
        outputs=playlist
    )


# ------------------------------------------------------------
# JavaScript:
# Automatically click NEXT when the audio ends.
#
# This means:
#
# Song 1 ends
#       ↓
# NEXT button is clicked automatically
#       ↓
# Song 2 starts
# ------------------------------------------------------------

auto_next_js = r"""
() => {

    let installed = false;

    function installAutoNext() {

        const audio = document.querySelector("audio");

        if (!audio || installed) {
            return;
        }

        installed = true;

        audio.addEventListener("ended", () => {

            console.log("Song ended -> loading next song");

            const buttons = Array.from(
                document.querySelectorAll("button")
            );

            const nextButton = buttons.find(
                b => b.innerText.includes("Next")
            );

            if (nextButton) {
                nextButton.click();
            }
        });
    }

    setInterval(installAutoNext, 1000);

    installAutoNext();
}
"""


# ------------------------------------------------------------
# Launch
# ------------------------------------------------------------

app.launch(
    share=True,
    debug=False,
    allowed_paths=[MUSIC_DIR],
    js=auto_next_js
)
