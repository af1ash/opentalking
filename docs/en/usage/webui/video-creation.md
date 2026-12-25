# Video Creation

Video Creation generates a downloadable narrated digital-human video. It differs from Realtime Conversation: you choose the avatar, audio source, and generation model first, then the backend generates the video offline and stores the result in the exported video asset library.

## Timeline editing

By default, Offline Video Production reads avatars, actions, timbres, and emotion references from `./data/db.sqlite3` on the OpenTalking server. Copy the LiveTalk SQLite file and its referenced media directories to `data/`, preserving their relative paths. Set `OPENTALKING_LIVETALK_SQLITE_PATH` to choose another database location. Posters, previews, and samples are served from local media, with paths resolved relative to the database directory by default. Set `OPENTALKING_LIVETALK_MEDIA_ROOT` to choose a different media root. The catalogs use LiveTalk asset IDs.

To load the catalog from the LiveTalk HTTP API, set the following in the OpenTalking API server's `.env` and restart the API.

```dotenv
OPENTALKING_OFFLINE_VIDEO_CATALOG_SOURCE=livetalk
OPENTALKING_LIVETALK_BASE_URL=http://127.0.0.1:18000
# Set when LiveTalk requires authentication.
# OPENTALKING_LIVETALK_API_TOKEN=
```

OpenTalking proxies avatar, motion, timbre and emotion lists and their previews. Set the source to `local` to use SQLite. API clients can select a source per request with `?source=local` or `?source=livetalk`. The separate `OPENTALKING_OFFLINE_VIDEO_BACKEND` setting selects the generation service.

Offline Video Production uses LiveTalk for speech and lip-sync video generation by default. For older clients that send OpenTalking IDs, use `OPENTALKING_LIVETALK_AVATAR_IDS` when the avatar names differ.

LiveTalk generates lip-sync video with MuseTalk or LatentSync and saves the result in the OpenTalking asset library. With the local catalog, OpenTalking writes the mixed audio to SQLite and the media directory. The LiveTalk renderer needs access to the same data. With the LiveTalk catalog, OpenTalking sends the mix to `POST /digital-human/api/audio/upload`. Reference generation, QuickTalk two-speaker dialogue, and RTMPS publishing continue to use their OpenTalking APIs. The voice play button reads the existing sample from the selected catalog source. Text-card preview and generation use the speech synthesis endpoint.


To run both generation steps on OmniRT, set the following in the **OpenTalking API server** `.env` and restart the API.

```dotenv
OPENTALKING_OFFLINE_VIDEO_BACKEND=omnirt
OPENTALKING_OFFLINE_VIDEO_OMNIRT_ENDPOINT=http://127.0.0.1:9000
# Uncomment when IndexTTS runs on a separate port.
# OPENTALKING_OFFLINE_VIDEO_OMNIRT_TTS_URL=http://127.0.0.1:9012/v1/text2audio/indextts
# Set when the OmniRT gateway requires authentication.
# OMNIRT_API_KEY=
```

The offline endpoint takes precedence over `OMNIRT_ENDPOINT`. When launching Mock mode or a local realtime model, offline generation can still read the OmniRT endpoint from `.env`. OmniRT mode uses IndexTTS for speech and LatentSync for video. Both OmniRT processes read the catalog's SQLite database and media directory through `OMNIRT_LIVETALK_SQLITE_PATH` and `OMNIRT_LIVETALK_MEDIA_ROOT`. With the local catalog, OpenTalking needs write access to the same database and media directory to save mixes and completed renders. Use IndexTTS 2.5 for speech duration adjustment. Set `OPENTALKING_OFFLINE_VIDEO_BACKEND=livetalk` to use LiveTalk's MuseTalk and LatentSync.

Open the Offline Video Production workspace (“离线视频制作”) and select an avatar. Click action names in the avatar’s library to append them to the selected video track in sequence. You can also import a local action video.

Enter narration, select a voice, and click “生成口播并加入音轨” to append the generated speech to the audio track. Click “播放时间线” to preview the actions and narration together. Drag the playhead to seek or move clips to align an action with a spoken phrase. Action videos play muted.

The arrangement lasts for the current editing session. If either video track contains clips, switching avatars requires confirmation. Choose No to keep the current avatar and clips, or Yes to clear both video tracks and switch while keeping the audio track.

## When to Use It

Use Video Creation for:

- Product demos, course narration, news broadcasts, and other file-based outputs.
- Uploading a prepared audio track and generating the matching talking-head video.
- Entering narration text, synthesizing audio with TTS, then generating video.
- Cloning a voice first, then using that cloned voice for narration.

It is not a realtime Q&A workflow and does not enter the LLM / STT / WebRTC conversation path.

![Video Creation page: select source, audio source, and generation model.](../../../assets/images/usage/webui/video-creation.png)

*Video Creation page: choose the source avatar on the left, configure offline generation in the center, and preview the result on the right.*

## Prerequisites

Start OpenTalking and make sure the target talking-head model is available:

- `quicktalk`: lightweight realtime or near-realtime narration generation.
- `wav2lip`: lip-sync generation from existing audio.
- `fasterliveportrait`: video generation with pasteback, motion multipliers, and finer expression controls.

You can open WebUI in Mock mode to learn the interface, but real video generation requires a model backend.

## Page Layout

### Source

The left Source area selects the digital human used in the video. Choose an existing avatar or click Upload Image to create a new image avatar.

Use a clear frontal or half-body image for uploads. After processing, the new image is added to the avatar library.

### Offline Generation

The center area controls generation:

- “Generation model”: choose a connected talking-head model, such as `quicktalk`, `wav2lip`, or `fasterliveportrait`.
- “Title”: saved title in the exported video library.
- “Audio source”: where the narration audio comes from.

Audio sources:

- “Upload audio”: upload a `wav`, `mp3`, `m4a`, `webm`, or other supported audio file.
- “Text synthesis”: enter narration text and use the current TTS provider and voice.
- “Cloned voice”: create a new voice from sample audio, then synthesize narration with it.

For text synthesis and cloned voices, preview the narration first before generating the video.

### Result

The right Result area shows the generated preview, download link, and asset-library entry. Generated videos are stored in the exported video asset library, where you can view, download, or delete them later.

## Steps

1. Open WebUI and switch the top navigation to “Video Creation”.
2. Select an avatar on the left, or upload an image to create one.
3. Choose a generation model that is connected in the current backend.
4. Enter a title.
5. Choose the audio source.
6. For text synthesis or cloned voice, preview the narration first.
7. Click Generate and Save.
8. Preview the result on the right, or open the asset library.

## Choosing Audio Source

### Upload Audio

Use this when you already have recorded narration, edited voice-over, or audio generated by an external TTS tool. Start with a short clip for validation.

### Text Synthesis

Use this for quick narration generation. Enter the script, then choose a TTS provider and voice. Preview and generation use the same TTS settings.

### Cloned Voice

Use this when the video needs a fixed brand or host voice. After cloning succeeds, WebUI applies the new voice to the current Video Creation flow.

## Common Issues

### Generation Model Is Disabled

The backend has not exposed that model. Check `--backend`, `--model`, whether the OmniRT / local runtime is running, or query `/models` for the connected status.

### Uploaded Audio Fails

Check audio format, file size, and API logs. If unsure, try a 3-5 second `wav` file first.

### TTS Preview Fails

Check provider credentials, voice id, and network access. Cloud TTS failures happen before talking-head generation starts.

### Result Does Not Preview

Read the page error first, then inspect API logs. If generation succeeded but playback fails, confirm that the browser supports the returned video codec.

## Offline Video Production workspace

The workspace fits the visible browser area. On wide screens, the timeline occupies the lower half of the workspace and its tracks adjust to the available height. On narrow or short screens, use the panel buttons to switch between Video Preview, Audio Generation, Video Assets, and Timeline. Scroll within the panels to reach overflow content.

The new **离线视频制作** (Offline Video Production) tab keeps the original Video Creation workspace available. Use the Avatar tab in the Video Assets panel to select an avatar and add actions. LiveTalk supplies the avatar and action catalogs.

Preview the composition in the center and edit clips on the timeline below. The upper-right corner of the video preview contains the aspect ratio, resolution, and preview playback controls. The Composition tab in the Video Assets panel controls the background and avatar placement. The play button on each text card synthesizes speech for preview. **全部生成音频** (Generate All Audio) and the regenerate button on each card add narration and its asset metadata to the timeline. On the timeline toolbar, choose a model and click **生成与保存** (Generate and Save) to generate a video from the audio track. Add audio to the timeline before generating video. After generation succeeds, use the buttons next to Generate and Save to add the result to the timeline, download it, or open the asset library. A confirmation appears in the lower-right corner.

New offline video projects default to a 9:16 aspect ratio, 2K resolution, the LatentSync model, and MP4. If the avatar's native resolution is below 2K, the workspace uses the highest available resolution for that avatar. Choose MOV, MKV, or MP4 to the right of the generation model on the timeline toolbar. Reopening a project restores its saved settings.

Each text card has its own speech duration factor, emotion weight, and optional emotion reference. New cards start with an emotion weight of 0. These settings apply to preview, single-card regeneration, and batch generation. With IndexTTS 2.5, a higher duration factor produces longer speech.

Generate and Save writes `project.json` next to the exported video and archives generated narration and local imports in `project-media`. In the asset library, use Edit on an exported video to restore its avatar, model, narration settings, composition, output settings, and timeline. Refreshing the offline editor reloads the saved project for the current export.

The timeline has two video tracks and one audio track. Clips append sequentially on their track. Drag clips to move them, including between the two video tracks; audio stays on its audio track. Drag either edge to trim or restore source media. Select **变速拉伸** (speed stretch) in the edge-operation selector to preserve the source in/out points while changing speed (0.1×–8×).

Click the ruler or an empty lane to seek, then select a clip and click Split or press `S`. Split clips preserve continuous source timing, including after trimming or speed changes. Zoom with the slider; snapping aligns moving clips to the playhead and same-track boundaries. Hold Shift while dragging to disable snapping temporarily.

Use the selector to the left of the ruler to choose 24, 30, or 50 fps. The default is 24 fps. The selection sets the editing step and export frame rate while preserving existing clip times. Undo/redo records each drag as one edit. Arrow keys move the selected clip by one frame. Shift+Arrow moves it by one second. Delete removes it. Ctrl/⌘ Z undoes and Ctrl/⌘ Shift Z redoes. You can also edit the selected clip's start time numerically. Video 2 covers Video 1 during overlaps. Video source audio is muted, and the audio track plays independently. Switching avatars with video clips on the timeline requires confirmation to clear both video tracks. The audio track is preserved. **Generate and Save** sends the current timeline snapshot as [`timeline`](../../docs/api/index.md#offline-video-timeline) alongside the mixed audio. The output remains a lip-sync video driven by the audio track. Media formats must be supported by the browser.

With the `livetalk` catalog source, avatars come from LiveTalk's `GET /digital-human/api/avatar/retrieve`. Actions come from `GET /digital-human/api/framesequence/retrieve?avatar_id=<UUID>&isstatic=false`. Cards display still images and load action video on demand when clicked. Adding an action uses its catalog duration when available and reads video metadata if needed. OpenTalking proxies the images and videos.

Timeline interactions adapt omniclip’s drag, source-trim, and split model to React. The upstream MIT license is retained at `apps/web/third_party/omniclip.LICENSE`.

Offline speech video also supports [LatentSync](../../model-support/models/latentsync.md) through a separate CLI process. Configure its Python environment and an avatar reference video first.
