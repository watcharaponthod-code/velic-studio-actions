# Velic Studio Roblox Shorts

GitHub Actions uses the reviewed Velic queue, encrypted gameplay footage, Kokoro English narration, captions, and FFmpeg to render vertical Shorts. The shared Cloudflare Worker dispatches this workflow. Maton checks the Velic Studio channel and remaining daily allowance before upload.

The source footage is encrypted with AES-GCM, with the key held in GitHub Actions Secrets. Add each reviewed story and its clip metadata to the files in shorts/. Publish mode requires the VELIC_AUTO repository variable. Keep credential and unencrypted footage files out of Git.
