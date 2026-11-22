# Money strategy: why every moment is exported twice

Short answer: **under 60 s for YouTube Shorts. For TikTok and Facebook, the whole story, between 65 s and 3 min.**
No single length earns the most everywhere, so ViralShorts renders each moment in two cuts.

| Platform | How it pays | Best length | File |
|---|---|---|---|
| YouTube Shorts | Shared ad pool split by your share of *engaged views* (creator gets 45%). The pay per view is the same for a 20 s and a 3 min Short. | **20-55 s.** Shorter means higher completion and more loops. Shorts can be up to 3 min, but one **over 1 minute with any Content ID claim is blocked worldwide** (GTA's in-game radio music can trigger claims). | `youtube_short.mp4` |
| TikTok | Creator Rewards Program pays only on **original** videos **longer than 1 minute** with at least 1,000 qualified For You views (watched 5 s or more). The rewards formula weighs originality, **play duration**, engagement and search value. Requires 10k followers, 100k views in 30 days, 18+, a personal account and an eligible country. | **65 s to 3 min, the complete story** (setup, then payoff, then reaction). Longer pays more only if people keep watching, so the cut is never padded. | `tiktok_facebook_long.mp4` |
| Facebook Reels | Content Monetization (invite-only) pays on performance. There's no length cap any more. Original content only; accounts that mostly post unoriginal content lose monetization. | Same long cut | `tiktok_facebook_long.mp4` |
| Instagram Reels | Usually no direct payout; it grows your audience. | 20-55 s | `youtube_short.mp4` |

## Staying inside the rules (no violations)

1. **Only post clips of your own streams and videos.** Your own gameplay recorded by you is original. Re-uploads,
   compilations and other people's clips are what get flagged as "unoriginal" on TikTok and Facebook.
2. **Add real editing, which the app does for you.** Burned-in captions, the hook, the layout and the commentary
   turn a raw cut into an edited video. Commentary in **your own voice** is the strongest originality signal.
   AI narration over generic footage is a known trigger for unoriginal-content flags. The AI voice here is one short
   line over your own gameplay, which is low risk, but you can turn it off with `--no-voice` or `commentary.enabled: false`.
3. **No watermarks or other platforms' logos.** The app exports clean files. Never upload a file downloaded from
   TikTok with its watermark to YouTube or Facebook, or the other way round.
4. **Music:** no copyrighted music in YouTube Shorts over 60 s. On TikTok, Creator Rewards videos should avoid
   commercial songs added on top. Use TikTok's Commercial Music Library or none.
5. **No duets, stitches or photo-mode posts for rewards.** Those formats don't earn under Creator Rewards.
6. **Don't buy views or use engagement bait.** Paid, promoted and artificial views don't count, and they can get
   the account removed from the program.

## Rules built into the app

1. **The hook comes first.** An on-screen hook plus a voice line run over the first 3 s. Most swipes away happen in the first 2 s.
2. **The short cut ends on the payoff.** It loops, and replays add views. **The long cut tells the whole story**:
   the AI starts it where the situation begins and ends it after the reaction, with no dead air at either end.
3. **Every clip links back to your long video.** In the Shorts upload screen, set "Related video" to the full stream.
   Long-form RPM is often 10-50 times higher than Shorts RPM.
4. **Pace your uploads.** 1-2 clips per day per platform, starting with the highest score (see `POSTING_PLAN.md`).
5. **Learn from your numbers.** After 2 weeks, compare the categories in each `clip.json` with your analytics.
   If 2-3 min TikToks hold viewers, keep them. If watch time drops after about 90 s, lower `clips.long.max_sec`.

Platform rules change often. The details above were checked in November 2026 against TikTok's Creator Rewards
announcement, YouTube's three-minute Shorts help page and recent creator guides. Before relying on them,
confirm in TikTok Studio, YouTube Studio and Facebook's Professional Dashboard for your country.
