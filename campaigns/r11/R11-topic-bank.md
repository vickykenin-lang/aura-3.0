# R11 Topic Bank: naye reel formats aur topics

Design Infra (Delhi NCR) ke Instagram autopost ke liye. Banaya 27 Dec 2026 ko, competitor research ke baad.

## Kyun badla

Jo interior reels India mein chal rahi hain, unme ye 5 cheezein common hain:

- ek reel mein kai alag pictures;
- 01/05 jaisa counter, taaki viewer ko pata ho kitna baaki hai;
- bada, padhne layak text;
- comment ka aasaan sawaal ("Comment 1 se 5");
- chhota end card.

Hamari purani reel mein ek hi picture zoom hoti thi aur end card 3.5–4 second ka tha. Isliye:

- **hook_tips reel band hai**, jab tak naye format approve na hon.
- **End card ab 1.5 second ka hai.**
- **Naya renderer** `r11/design_kit/reel_formats.py` hai, jisme do layout hain:
  - `listicle`: 5 options, dark psychology, contractor aur world styles reels ke liye;
  - `before_after`: before/after reels ke liye.

## Har reel ke pakke niyam

- Har picture par "Design concept" likha ho. "AI-generated" tag nahi lagana.
- Koi jhootha daava nahi:
  - na "sabse sasta", na "100% guarantee";
  - koi number ya statistic tabhi, jab source ho;
  - rate sirf founder ke diye hue range se.
- Kisi brand, builder ya contractor ka naam lekar burai nahi karni.
- WhatsApp number exact ho: brand spec ka `whatsapp_display`.
- Har reel ke end mein comment ka sawaal, phir 1.5 second ka end card.
- "360" shabd screen par nahi likhna.
- Music: Indian raga.
- Voice: Sarvam (Hindi). Key save ho gayi hai (28 Dec). Live tabhi hogi jab founder sample sun ke "haan" bole (`voice.VOICE_LIVE`). Tab tak text aur music.

## Live: sirf naye format, random (founder, 28 Dec 2026)

Founder: "Sare format lo random", phir "purana nahi chahiye, naya chahiye".

29 Dec 2026 se 07:00 ki reel sirf in 5 naye formats mein se aati hai:

- 5 options
- dark psychology
- contractor
- before/after
- duniya ke styles

Kaise chalta hai:

- **Order:** har 5 din mein har format ek baar, random order mein (`content_agent.rotation_cycle`). Koi format 2 din ke andar dobara nahi aata.
- **Pehle se bane kits:** 29 aur 30 Dec ke kit pehle ban chuke the. Unki reel unke post hone se pehle naye format mein badal di jaati hai (`backfill_formats`), har run mein ek kit.
- **Topic aur picture:** bari-bari se aate hain. Jo topic, style ya photo pehle chal chuka hai, woh baad mein aata hai (`concepts.json` mein `reel_format`).
- **Fallback:** agar kisi din format nahi ban paaya (picture kam, quota khatam, check fail, OCR fail), to us din classic reel jaati hai. Log mein wajah likhi rehti hai.
- **Voice:** Sarvam, Hindi. Har segment ki ek line hoti hai. Reel utni lambi ho jaati hai jitni line chahiye.
- **Code:**
  - `formats.py`: kya dikhana aur bolna hai
  - `reel_formats.py`: reel banana
  - `topic_bank.py`: topics
  - `stock.py`: Pexels

Neeche wala hafte ka plan shuru ka idea tha. Ab order random hai.

## Hafte ka plan (07:00 reel)

| Din | Format | Picture kahan se |
|---|---|---|
| Som | 5 options: "Comment 1 se 5" | Purane concepts ki library (ek hi room ke 5) |
| Mangal | Dark psychology of interiors | Library |
| Budh | Room 360 (classic) | Us din ka concept |
| Guru | Contractor se kaise nipatein | Library |
| Shukra | Before / after | Us din ka concept, aur edit model se "pehle" wala saadha kamra |
| Shani | Duniya ke styles, Indian ghar mein | Stock photo (credit ke saath), aur hamara concept |
| Ravi | Galtiyan / chhoti jagah ke jugaad | Library |

19:00 ka carousel usi din ke topic ke points slides mein dega. Carousel zyada save hote hain.

Library ka hisaab:

- Abhi 34 concepts hain. Bedroom 7+, dining 4, living, foyer, office, wardrobe aur kids room 3–3.
- Har din ek aur jud jaata hai.
- "5 options" reel mein naya image nahi banta, isliye koi extra kharcha nahi.

---

## A. Dark psychology of interior design

Format: hook (sawaal) → 4 "tricks" → 1 "aapka kaam" (tip) → comment sawaal.

Shabd naram rakhne hain ("aksar", "zyada lagta hai"). Koi research claim bina source ke nahi.

1. **Sample flat itna bada kyun lagta hai?** (sample bana hua hai)
   - Points: chhota furniture; har light on; badi mirror; saamaan gayab.
   - Tip: tape le jao aur apne bed ka size floor par naap ke dekho.
2. **Showroom mein sofa itna achha, ghar aake kyun nahi?**
   - Points: showroom ki spot lighting; bade hall mein chhota dikhta hai; cushion styling; 2 minute baithe, 2 saal nahi.
   - Tip: apne kamre ka size leke jao, 10 minute baith ke dekho.
3. **Ghar "mehenga" kaise lagta hai, bina mehenge saaman ke?**
   - Points: warm light (2700–3000K); curtain ceiling se floor tak; ek jaise handle aur fittings; kam lekin bade decor piece.
4. **Ghar mein ghuste hi pehle 5 second.**
   - Points: foyer ki light; joote dikhne nahi chahiye; ek statement piece; mirror; khushboo.
5. **Ek kamra, 3 lighting, 3 alag mood.**
   - Points: tube light; cove light; layered (cove, lamp aur spot).
   - Before/after ke saath bhi chal sakta hai.
6. **Curtain ki ek trick se kamra ooncha.**
   - Points: rod ceiling ke paas; curtain floor tak; deewar ke rang ka curtain; vertical lines.
7. **Instagram wali photo vs asli ghar.**
   - Points: wide lens; styling; sab lights on; saaman hata ke.
   - Tip: designer se asli site ki photo maango.
   - Ye hamari imaandari bhi dikhata hai: hum "Design concept" likhte hain.
8. **Kitchen counter khaali kyun rakhein?**
   - Points: khule saaman se jagah chhoti lagti hai; har cheez ka darwaze ke peeche ghar; ek tray rule; appliance garage.
9. **3 ka rule: designer decor kaise jamaate hain.**
   - Points: odd number; alag height; ek bada; ek texture.
10. **Mirror kahan lagao, kahan nahi.**
    - Points: khidki ke saamne (roshni double); bikhre kone ke saamne nahi; bed ke bilkul saamne kai log pasand nahi karte; foyer mein.
11. **Rang aur mood: designer bedroom mein kaunse rang chunte hain.**
    - Aksar log neutral ya halka rang pasand karte hain, bold rang ek deewar par.
    - Ye "dimaag par asar" ka daava nahi hai, designer ki pasand ki baat hai.
12. **Builder ka "spacious 3BHK": brochure padhne ke 4 sawaal.**
    - Points: carpet area vs super area; column kahan hain; deewar ki moti; khidki ki height.
    - Sirf sawaal, koi aarop nahi.

## B. Contractor se kaise nipatein (How to handle contractors)

Format: hook → 4–5 points → comment sawaal ("Aapko kaunsi galti mehengi padi?"). Har point likhit mein lene par zor.

1. **Advance dene se pehle ye 4 cheezein likhwa lo.** (sample bana hua hai)
   - Points: item-wise quotation; brand aur grade; kishton mein payment; date aur warranty.
2. **Quotation mein ye shabd dikhein to matlab pucho.**
   - Shabd: "lump sum", "as per site", "approx", "equivalent brand", "extra as actual".
   - In sab ka matlab likhit mein lo.
3. **Plywood ka grade kaise pehchanein.**
   - Har sheet par IS mark dekho: IS 710 marine / BWP, IS 303 MR / commercial.
   - Moti (thickness) naap ke dekho.
   - Kitchen aur bathroom ke paas waterproof grade ki baat karo.
4. **Site par roz 5 minute: kya check karein.**
   - Points: aaya hua material vs quotation; brand ki mohar; level; edge banding; safai.
5. **Payment ki kishtein: ek example.**
   - Kishtein: booking → material site par → dhaancha (carcass) → finish → handover ke baad aakhri hissa (snag list theek hone par).
   - Example hai, niyam nahi. Percentage founder batayenge.
6. **Design beech mein badla? Pehle kharcha likhit mein.**
   - Change order, nayi date, naya rate.
7. **Handover se pehle 12 cheezein check karo (snag list).**
   - Points: drawer; shutter ka gap; hinges; silicone; switch; paint touch-up; seepage; level; hardware; lights; safai; chabiyan.
8. **Warranty kis cheez ki, kiski?**
   - Hardware ki warranty company deti hai, kaam (workmanship) ki contractor.
   - Dono likhit mein lo.
9. **Designer, contractor, turnkey: kaun kya karta hai?** Seedha samjhana, kisi ki burai nahi.
10. **Interior ka sahi order.**
    - Order: electrical aur plumbing → false ceiling → flooring → carpentry → paint → lights.
    - Galat order mein todna padta hai.
11. **Material khud kharidein ya contractor se?** Dono ke fayde aur nuksaan.
12. **Labour rate vs item rate: kya behtar?** Fayde aur nuksaan. Rate tabhi, jab founder dein.

## C. Duniya ke styles, Indian ghar mein (World styles)

Format, har style ke liye:

1. stock photo, credit ke saath ("Photo: naam / Pexels");
2. us style ki 3 pehchaan;
3. hamara concept: wahi style, Indian flat ke size aur roshni mein;
4. "Indian ghar mein kaise: 3 cheezein";
5. comment sawaal: "Kaunsa style aapke ghar mein?"

Stock photo ko kabhi apna design nahi batana. Concept par "Design concept" likhna.

| Style | Pehchaan | Indian ghar mein kaise |
|---|---|---|
| Italian | Marble, arch, brass, symmetry | Living mein marble-look wall, arch niche, brass light |
| Ottoman / Turkish | Patterned tiles, neeche baithak (divan), lanterns, kaleen | Bay window par divan, pooja ya foyer mein pattern tile, lantern light |
| Russian classic | Moulding, chandelier, gehre rang | Dining mein wall moulding, ek chandelier, gehra hara ya neela |
| American mid-century | Patle pairon wala furniture, walnut, khula plan | Living mein walnut TV unit, slim legs sofa |
| American farmhouse | Shiplap, kitchen island, safed aur lakdi | Kitchen mein chhota island, shiplap-look panel |
| French / Parisian | Wall panel moulding, herringbone floor, marble | Bedroom mein panel moulding, herringbone wooden flooring |
| Scandinavian | Halki lakdi, safed, kapde (textile) | Kids ya guest room, halki ply finish |
| Japanese / Japandi | Neecha furniture, lakdi, sliding door, kam saaman | Master bedroom mein low bed, sliding wardrobe |
| Moroccan | Zellige tile, arch, brass lantern | Bathroom backsplash, balcony mein lantern aur arch |
| Mediterranean / Greek | Safed deewar, neela, arch, terracotta | Balcony aur terrace |
| Art Deco | Geometric, velvet, sona | Bar unit, powder room |
| Industrial (loft) | Exposed brick, kaala metal | Home office, cafe-style dining |

Delhi ke hisaab se saavdhaani:

- Dhool zyada hai, isliye khule shelves kam rakhna.
- Garmi zyada hai, isliye gehre rang ek deewar tak.

Production ka tareeka:

- Stock photo GitHub Actions mein Pexels API se aayegi. Wahan internet khula hai.
- Founder ko free Pexels API key banakar khud GitHub secret `PEXELS_API_KEY` mein daalni hogi. Key chat mein kabhi nahi.
- Pexels license:
  - commercial use aur modify karna allowed;
  - credit zaroori nahi, phir bhi API guideline photographer aur Pexels ka credit maangti hai, isliye hum credit denge;
  - photo mein dikhne wale log ya brand se endorsement nahi jataana.
- Unsplash ya Openverse use karein to sirf CC0 / PDM / CC BY photo lena. CC BY-SA aur ND nahi.

## D. 5 options: "Comment 1 se 5"

Sample bana hua hai: "Aapka bedroom kaunsa?". Aage ke topics:

- TV unit;
- false ceiling;
- wardrobe shutter;
- kitchen ke rang;
- pooja unit;
- foyer;
- balcony;
- living ke colour combo;
- dining table ke style.

Picture library se aati hai: ek room ke 5 alag style. Library badhne ke saath har room ka option khulega.

## E. Before / after

Sample bana hua hai: saadha living room → "Warm luxury living".

- **Production mein "pehle" wali photo:** edit model (content-studio, flux-2-klein) hamare concept se usi angle ka saadha kamra banayega. Uspar bhi "Design concept" likha hoga.
- **Sabse achha:** asli client ke kamre ki photo, client ki permission ke saath. Founder ki asli site photos aayengi to wo pehle chalengi.

## F. Galtiyan aur jugaad

Topics:

- naye flat mein 5 galtiyan;
- 2BHK mein storage ke 5 jugaad;
- seedhi ke neeche ki jagah;
- chhoti balcony;
- kitchen ki 5 galtiyan;
- switch board ki galat jagah;
- wardrobe mein loft kyun.

## G. Material comparison (founder ke rate aane ke baad)

- Laminate vs veneer vs PU vs acrylic.
- Quartz vs granite.
- Wooden flooring vs wooden-look tile.
- Gypsum vs POP ceiling.

Rate ke bina sirf look, maintenance aur kahan use karein.

## Founder se kya chahiye

1. `SARVAM_API_KEY`: save ho gayi (28 Dec). Voice sample sun ke "haan" chahiye.
2. `PEXELS_API_KEY`: save ho gayi (28 Dec).
3. Rate ranges: material comparison aur payment-kisht example ke liye.
4. Asli site ki photo aur video: before/after aur trust ke liye.
5. Formats: haan, sab random (28 Dec).
