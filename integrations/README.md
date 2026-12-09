# Optional integrations

The core of story-to-social is a command-line tool: point it at a video, a transcript and a story, and it
writes a job folder. Everything below is optional plumbing for a newsroom that wants a drop-folder workflow
instead of a terminal. None of it is needed to run the tool or its tests.

## Google Drive + n8n

`n8n/story-to-social.example.json` is an importable n8n workflow that:

1. polls a Google Drive "inbox" folder every five minutes,
2. downloads the new files to a work folder on the machine that runs n8n,
3. runs `s2s run` on them,
4. uploads the renders, captions and cover frames to a Drive "output" folder,
5. emails a "cuts ready" note that reminds the editor to read `review.html` before posting.

It is deliberately small. Before importing it:

- Replace `YOUR_DRIVE_INBOX_FOLDER_ID` and `YOUR_DRIVE_OUTPUT_FOLDER_ID` in the CONFIG node.
- Set the `S2S_NOTIFY_TO` environment variable for n8n (the address that gets the email).
- Attach your own Google Drive and Gmail credentials to the Drive and Gmail nodes. The file ships with none.
- n8n must run on a host where `s2s` and `ffmpeg` are installed (the Execute Command node calls them). For
  model planning, either set `ANTHROPIC_API_KEY` (or sign in with `ant auth login`) in that environment or add `--llm ollama --model qwen3.5:9b`
  to the command and run Ollama on the same host. The workflow file is a template: the tests and CI
  don't exercise it.
- The file names `video.mp4`, `transcript.srt` and `story.txt` in the Execute Command node are placeholders;
  adapt them to how your team names inbox files, or add a Code node that picks the files by extension.

Two things to plan for when it runs unattended:

- Large videos should not pass through n8n's memory. If the host has Google Drive for desktop, skip the
  download step and point `s2s run --video` at the synced file instead.
- Keep the editorial hold visible downstream. Cuts that the checks block render with an "Editorial review"
  tag and are marked in `social_copy.md`; don't automate posting around that.

## Running on a schedule without n8n

Any scheduler that can run a shell command works. A cron entry that processes a synced folder:

```cron
*/10 * * * *  cd /path/to/work && s2s run --video inbox/video.mp4 --transcript inbox/transcript.srt \
              --story inbox/story.txt --job jobs/$(date +\%Y\%m\%d-\%H\%M) -q
```

On macOS, a launchd agent with `StartInterval` does the same; on Linux, a systemd timer. Keep any API key in
the scheduler's environment, not in the command line.
