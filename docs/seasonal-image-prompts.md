# Seasonal image prompts

Optional artwork for the seasonal themes. The app works without these files: if one is missing it is silently skipped and the built-in CSS/SVG decoration is used. Drop a file at the exact path and it appears (no code change).

Common rules for every image:
- Format: WebP (lossy quality 80-85 with transparency, or lossless if the edges look rough). Keep each file under 150 KB.
- Transparent background (alpha). If the generator cannot output transparency, generate on a flat pure-white or pure-green background and remove it afterwards (e.g. remove.bg, Photoshop, Photopea) before exporting.
- No text, no logos, no watermarks, no people. The app overlays its own UI and greeting text.
- Brand colours: deep green (#14532d) and copper/gold (#b45309). Keep the middle area clear and uncluttered.
- Images are purely decorative and never receive taps.

## 1. Christmas header
- Path: `apps/web/public/seasonal/christmas-header.webp`
- Size: 1600 x 240 px (20:3 wide strip). Shown across the very top of every screen, about 96 px high on phones, cropped from the bottom.
- Prompt:
  > Wide horizontal Christmas border strip, 1600x240, transparent background. Decoration hangs from the very top edge only: a garland of pine branches with red berries, golden baubles, small gift-wrapped ornaments and warm twinkling string lights, soft snow dusted on the branches. Flat, clean vector-style illustration with gentle shading, rich deep green and gold with touches of red. The bottom 55% of the strip is fully transparent and empty. No text, no characters.

## 2. Christmas wallet card overlay
- Path: `apps/web/public/seasonal/christmas-wallet.webp`
- Size: 1200 x 720 px (5:3). Stretched over the wallet balance card (card is roughly 340 x 200; it is cover-fitted, so keep important art within 8% of the edges).
- Prompt:
  > Christmas corner decoration overlay for a credit-card style panel, 1200x720, transparent background. Pine branches with red berries, golden baubles and a few snowflakes tucked into the top-right and bottom-left corners only, soft glow, a sprinkle of tiny gold stars. The entire centre (about 65% of the area) must be fully transparent and empty so text stays readable. Flat vector illustration, deep green, gold, and red accents. No text, no characters.

## 3. New Year header
- Path: `apps/web/public/seasonal/newyear-header.webp`
- Size: 1600 x 240 px (20:3 wide strip). Shown across the top of every screen from 1 January.
- Prompt:
  > Wide horizontal New Year celebration border strip, 1600x240, transparent background. Along the top edge: bursting golden and emerald fireworks, hanging gold and silver streamers, glittering stars and small champagne-gold confetti. Elegant, festive, clean vector style with soft glow. The bottom 55% of the strip is fully transparent and empty. No numbers, no text, no characters.

## 4. Easter header
- Path: `apps/web/public/seasonal/easter-header.webp`
- Size: 1600 x 240 px (20:3 wide strip). Shown across the top of every screen while Easter is on.
- Prompt:
  > Wide horizontal Easter border strip, 1600x240, transparent background. Along the top edge: pastel bunting flags, hand-painted Easter eggs in pink, sky blue, soft yellow and mint, tulips and daisies with green leaves, a tiny chick peeking in. Soft, cheerful, clean vector style. The bottom 55% of the strip is fully transparent and empty. No text, no people.

## Checking it worked
1. Put the file at the exact path above (the `public/seasonal/` folder already exists).
2. Switch the matching theme on in Director > Seasonal themes.
3. Hard-refresh the app. Missing or broken files simply do not show.

---

# MonieKing Groups onboarding images (6 screens)

These are NOT seasonal and they are NOT transparent. They are the pictures on the six "How MonieKing Groups works" screens (shown the first time someone opens Groups, and again from the **?** button on the Groups screen). The app works without them: a missing file shows a soft green panel with an icon instead. Drop each file at its exact path and it appears (no code change).

**These rules replace the "no people" rule above for this section.** Friendly people ARE wanted here.

## Rules for all six images
- Save to the folder: `apps/web/public/groups/onboarding/` (the folder already exists).
- Format: WebP, quality 80-85, under 200 KB each. Export size **1080 x 1400 px** (portrait, about 3:4). If ChatGPT gives you a PNG or JPG, convert it (squoosh.app or any converter) and use the exact file name in the table below.
- Opaque background, NOT transparent. Each picture sits at the top of the screen and its **bottom 35% fades into very dark green `#021C0E`**, where the app prints the title and text on top. So: keep every face, hand and important object inside the **top 60%** of the picture, and make the bottom 35% calm, dark and empty (the app adds its own fade, but a dark-green bottom gives the best blend).
- Colour palette, use these exact colours in every prompt: deep green `#052E16` and `#064E3B` (backgrounds and clothes), emerald `#10B981` (glows and highlights), warm amber-gold `#F59E0B` and `#FCD34D` (money, coins, highlights), copper `#B45309` (small accents), soft cream `#FEF3C7` (paper, clothing, light). Background overall dark green. Warm, friendly, hopeful mood.
- Style, the same for all six so they look like one set: flat modern illustration with soft gradients and gentle shading, rounded shapes, slightly 3D, clean and uncluttered. Characters are friendly Nigerian adults of mixed ages, dressed in everyday modern or light traditional clothing, warm skin tones, big natural smiles. Full faces, no distortion, correct hands.
- NO text, NO letters, NO numbers, NO logos, NO brand names, NO watermarks anywhere in the picture. NO real bank notes or real-looking currency (use golden coins and abstract shapes). The app adds all the words.
- Tip: generate the first picture, then in the same chat say "use exactly this same style, palette and character look for the next picture" so the set matches. Ask for a 3:4 portrait image.

## File names (use exactly these)

| # | Screen | Save the file as | Full path |
|---|---|---|---|
| 1 | Welcome | `groups-1-welcome.webp` | `apps/web/public/groups/onboarding/groups-1-welcome.webp` |
| 2 | Start a group, or join one | `groups-2-start-or-join.webp` | `apps/web/public/groups/onboarding/groups-2-start-or-join.webp` |
| 3 | Agree the plan | `groups-3-the-plan.webp` | `apps/web/public/groups/onboarding/groups-3-the-plan.webp` |
| 4 | Pay from your wallet | `groups-4-pay-from-wallet.webp` | `apps/web/public/groups/onboarding/groups-4-pay-from-wallet.webp` |
| 5 | Nobody moves the money alone | `groups-5-nobody-alone.webp` | `apps/web/public/groups/onboarding/groups-5-nobody-alone.webp` |
| 6 | Try it safely / You're all set | `groups-6-ready.webp` | `apps/web/public/groups/onboarding/groups-6-ready.webp` |

## 1. Welcome  ·  `groups-1-welcome.webp`
Screen title: "Save together, with every naira on record".
> Portrait illustration, 3:4 ratio, 1080x1400. Flat modern style with soft gradients and gentle shading, rounded friendly shapes, slightly 3D. Six friendly Nigerian people of different ages (two elders, two adults, a young woman, a young man) standing close together, shoulder to shoulder, smiling warmly at the viewer. In front of them, a big glowing golden pot (a shared savings pot) overflowing with golden coins, with a soft amber-gold light shining up on their faces. Tiny golden sparkles and emerald-green glow in the air. Everyone sits in the top 60% of the image. The background is deep green (#052E16 to #064E3B) with soft emerald light and faint round shapes. The bottom 35% of the image fades smoothly to very dark green (#021C0E) and is empty. Palette only: deep green, emerald #10B981, amber-gold #F59E0B and #FCD34D, soft cream #FEF3C7, small copper #B45309 accents. No text, no letters, no numbers, no logos, no watermark, no real banknotes.

## 2. Start a group, or join one  ·  `groups-2-start-or-join.webp`
Screen title: "Start a group, or join one".
> Portrait illustration, 3:4 ratio, 1080x1400. Same flat modern style, soft gradients, rounded shapes, slightly 3D, same palette and the same friendly Nigerian characters look as the previous picture. A warm smiling woman in the centre holds up a smartphone showing an abstract glowing invitation link (a chain-link icon with golden sparkles, no words). From the phone, soft glowing golden lines curve out to three other smiling people around her (a man in a cap, an older woman in a gele headwrap, a young man), each reaching their own phone, showing the invitation travelling to them. Deep green background (#052E16 to #064E3B) with emerald #10B981 glow, subtle dotted connection lines. All characters and phones in the top 60%; the bottom 35% fades smoothly to very dark green (#021C0E) and is empty. Palette: deep green, emerald, amber-gold #F59E0B and #FCD34D, cream #FEF3C7, copper #B45309 accents. No text, no letters, no numbers, no logos, no watermark.

## 3. Agree the plan  ·  `groups-3-the-plan.webp`
Screen title: "Agree the plan before you join".
> Portrait illustration, 3:4 ratio, 1080x1400. Same flat modern style, same palette and characters look. A small group of four smiling Nigerian people (two women, two men, mixed ages) sit around a round table, looking happily at a large cream-coloured paper plan lying on the table: the paper shows only abstract shapes, a calendar grid with a few golden dots, a rising bar, a tick mark inside a green circle (no readable words, no numbers). One person is giving a thumbs up, another is pointing at the calendar. A small stack of golden coins and a small green plant on the table. Deep green background (#052E16 to #064E3B) with soft emerald light. Everything important in the top 60%; the bottom 35% fades smoothly into very dark green (#021C0E), empty. Palette: deep green, emerald #10B981, amber-gold #F59E0B and #FCD34D, cream #FEF3C7, copper #B45309 accents. No text, no letters, no numbers, no logos, no watermark.

## 4. Pay from your wallet  ·  `groups-4-pay-from-wallet.webp`
Screen title: "Pay from your MonieKing wallet".
> Portrait illustration, 3:4 ratio, 1080x1400. Same flat modern style, same palette and characters look. A cheerful young Nigerian man in a green shirt holds a large modern smartphone in the centre. On the phone screen, an abstract glowing wallet icon with a golden coin dropping into it and a green circular tick (no words, no numbers). Golden coins float up from the phone and drift toward a shared glowing golden pot at the top right, with small round avatar bubbles of three other smiling members, each with a small green tick beside them, around the pot. Deep green background (#052E16 to #064E3B) with emerald #10B981 glow and golden sparkles. Subjects in the top 60%; the bottom 35% fades smoothly to very dark green (#021C0E), empty. Palette: deep green, emerald, amber-gold #F59E0B and #FCD34D, cream #FEF3C7, copper #B45309 accents. No text, no letters, no numbers, no logos, no watermark, no real banknotes.

## 5. Nobody moves the money alone  ·  `groups-5-nobody-alone.webp`
Screen title: "Nobody moves the money alone".
> Portrait illustration, 3:4 ratio, 1080x1400. Same flat modern style, same palette and characters look. A large friendly golden-and-green vault or safe box with a glowing round door in the centre, secured with THREE separate glowing golden keys turning at the same time. Three smiling Nigerian people (an older man in a cap, a woman in a headwrap, a young woman) each hold one key, standing around the safe and looking confident. A soft shield shape with a tick mark glows above the safe. A few small golden coins rest at the base. Deep green background (#052E16 to #064E3B) with emerald #10B981 glow. All the subjects in the top 60%; the bottom 35% fades smoothly to very dark green (#021C0E), empty. Palette: deep green, emerald, amber-gold #F59E0B and #FCD34D, cream #FEF3C7, copper #B45309 accents. No text, no letters, no numbers, no logos, no watermark, no real banknotes.

## 6. Try it safely / You're all set  ·  `groups-6-ready.webp`
Screen title: "Try it safely first" (during the pilot) or "You're all set" (once real money is live). One picture serves both, so keep it happy and neutral.
> Portrait illustration, 3:4 ratio, 1080x1400. Same flat modern style, same palette and characters look. A joyful group of five Nigerian people of mixed ages celebrating together, arms raised or high-fiving, big smiles, light golden confetti and sparkles falling around them, a bright rising sun-like golden glow behind them. A small gift-like golden chest with coins sits in front, lid open and glowing. Deep green background (#052E16 to #064E3B) with warm emerald #10B981 light. People in the top 60%; the bottom 35% fades smoothly to very dark green (#021C0E), empty. Palette: deep green, emerald, amber-gold #F59E0B and #FCD34D, cream #FEF3C7, copper #B45309 accents. No text, no letters, no numbers, no logos, no watermark, no real banknotes.

## Checking it worked
1. Put the six files in `apps/web/public/groups/onboarding/` with the exact names above, commit, and deploy the web app.
2. Open Groups as a pilot tester. The walk-through shows on the first visit. To see it again: tap the **?** at the top right of the Groups screen. (If you already opened Groups on that phone, the **?** is the only way, because the first-visit screen shows once.)
3. A picture that is missing or the wrong name just shows the green panel with an icon, so nothing breaks.
4. If the words are hard to read on a picture, the bottom of that picture is too bright or busy: regenerate it with "bottom 35% empty and very dark green".
