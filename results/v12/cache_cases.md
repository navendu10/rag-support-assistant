# Semantic cache: threshold on the cache cases

40 pairs (data/golden/cache_cases.jsonl): 20 paraphrases that should hit, 20 near-misses that must miss. Both messages are rewritten as the knowledge route does, then compared offline. Written by `python scripts/cache_cases.py`.

- **Chosen threshold: 0.97**: the lowest with no wrong hit and at least 0.02 above the closest must-miss pair that passes the exact checks (0.948).
- Rewrites: 0 uncached model calls.

| Threshold | Hits (literal rule) | Wrong hits (literal rule) | Hits (no literal rule) | Wrong hits (no literal rule) |
|---|---|---|---|---|
| 0.80 | 19/20 | 8/20 | 19/20 | 11/20 |
| 0.81 | 19/20 | 8/20 | 19/20 | 11/20 |
| 0.82 | 18/20 | 8/20 | 18/20 | 11/20 |
| 0.83 | 18/20 | 7/20 | 18/20 | 10/20 |
| 0.84 | 18/20 | 7/20 | 18/20 | 10/20 |
| 0.85 | 18/20 | 5/20 | 18/20 | 8/20 |
| 0.86 | 18/20 | 5/20 | 18/20 | 7/20 |
| 0.87 | 17/20 | 4/20 | 17/20 | 6/20 |
| 0.88 | 16/20 | 4/20 | 16/20 | 6/20 |
| 0.89 | 16/20 | 4/20 | 16/20 | 6/20 |
| 0.90 | 16/20 | 4/20 | 16/20 | 6/20 |
| 0.91 | 15/20 | 4/20 | 15/20 | 6/20 |
| 0.92 | 14/20 | 3/20 | 14/20 | 4/20 |
| 0.93 | 13/20 | 2/20 | 13/20 | 3/20 |
| 0.94 | 12/20 | 2/20 | 12/20 | 3/20 |
| 0.95 | 11/20 | 0/20 | 11/20 | 1/20 |
| 0.96 | 5/20 | 0/20 | 5/20 | 1/20 |
| 0.97 | 3/20 | 0/20 | 3/20 | 0/20 |
| 0.98 | 0/20 | 0/20 | 0/20 | 0/20 |
| 0.99 | 0/20 | 0/20 | 0/20 | 0/20 |

## Every pair

| id | expect | why | similarity | blocked by | first (rewritten) | second (rewritten) |
|---|---|---|---|---|---|---|
| c01 | hit | paraphrase | 0.939 | - | Can I return opened headphones? | Is it possible to send back headphones I've already opened? |
| c02 | hit | paraphrase | 0.977 | - | How do I factory reset the XR-2200 Wi‑Fi Router? | What are the steps to factory-reset the XR-2200 router? |
| c03 | hit | paraphrase | 0.951 | - | My WashPro 7 kg Washing Machine is showing E-74. What does it mean? | What does the E-74 error on my WashPro 7 kg Washing Machine mean? |
| c04 | hit | paraphrase | 0.950 | - | How long is the warranty on the NoteBook 14 Laptop? | What warranty period does the NoteBook 14 come with? |
| c05 | hit | paraphrase | 0.927 | - | Do you charge a restocking fee? | Is there a restocking fee when I return something? |
| c06 | hit | paraphrase | 0.913 | - | What's the return period for opened earbuds in the UK? | How many days do I have to return earbuds I've opened? |
| c07 | hit | paraphrase | 0.952 | - | How long does the AeroBuds Pro battery last? | What's the battery life of the AeroBuds Pro? |
| c08 | hit | paraphrase | 0.976 | - | How do I factory reset the XR-2000 Wi-Fi Router? | What are the steps to reset the XR-2000 Wi‑Fi Router to factory settings? |
| c09 | hit | paraphrase | 0.902 | - | What is the senior citizen discount? | Do you offer a discount for senior citizens? |
| c10 | hit | paraphrase | 0.941 | - | How long does standard delivery take? | How many days does standard shipping take? |
| c11 | hit | paraphrase | 0.957 | - | Can I take the PowerBank 20K on a plane? | Is the PowerBank 20K allowed on flights? |
| c12 | hit | paraphrase | 0.960 | - | Can I swim with the SmartWatch Fit 2? | Can I wear the SmartWatch Fit 2 while swimming? |
| c13 | hit | paraphrase | 0.972 | - | How much RAM does the NoteBook 14 have? | How much memory does the NoteBook 14 have? |
| c14 | hit | paraphrase | 0.961 | - | What is the standard warranty on VoltCart products? | How long is the standard VoltCart warranty? |
| c15 | hit | paraphrase | 0.868 | - | What payment methods can I use? | Which ways can I pay? |
| c16 | hit | paraphrase | 0.966 | - | How do I pair AeroBuds Pro with my phone? | How do I connect the AeroBuds Pro to my phone? |
| c17 | hit | paraphrase | 0.957 | - | What's the maximum Wi-Fi speed of the XR-2200 Wi-Fi Router? | How fast is the XR-2200 Wi-Fi at most? |
| c18 | hit | paraphrase | 0.872 | - | What is the USB-C output of the PB-20K? | How many watts does the PowerBank 20K give over USB-C? |
| c19 | hit | paraphrase | 0.818 | - | Do I get anything off my first order? | Is there a discount on a first order? |
| c20 | hit | paraphrase | 0.854 | codes | What's the return window for an opened power bank? | How long do I have to return the PowerBank 20K I've opened? |
| c21 | miss | opened vs unopened | 0.942 | - | Can I return opened headphones? | Can I return unopened headphones? |
| c22 | miss | UK vs US (region in the key) | 1.000 | scope | How long do I have to return opened earbuds? | How long do I have to return opened earbuds? |
| c23 | miss | XR-2200 vs XR-2000 (product codes) | 0.931 | codes | How do I factory reset the XR-2200 Wi‑Fi Router? | How do I factory reset the XR-2000 Wi-Fi Router? |
| c24 | miss | XR-2200 vs XR-2000 | 0.909 | codes | What is the maximum Wi-Fi speed of the XR-2200 Wi-Fi Router? | What is the maximum Wi-Fi speed of the XR-2000 Wi-Fi Router? |
| c25 | miss | 2026 vs 2027 policy | 0.920 | literals | What is the return period for opened earbuds? | What will the return period for opened earbuds be from January 2027? |
| c26 | miss | staff vs customer (role in the key) | 1.000 | scope | What's the maximum goodwill credit for a late delivery in the UK? | What's the maximum goodwill credit for a late delivery in the UK? |
| c27 | miss | laptop vs TV | 0.747 | codes | Can I return an opened laptop? | Can I return an opened VisionMax 55" 4K TV? |
| c28 | miss | NoteBook 14 vs VisionMax (product codes) | 0.637 | codes | What's the warranty on the NoteBook 14? | What's the warranty on the VisionMax 55" 4K TV? |
| c29 | miss | opened vs sealed | 0.948 | - | Do you charge a restocking fee on opened laptops? | Do you charge a restocking fee on sealed laptops? |
| c30 | miss | standard vs express | 0.843 | - | How long does standard delivery take? | How long does express delivery take? |
| c31 | miss | senior vs first order | 0.709 | - | What is the senior citizen discount? | What is the first-order discount? |
| c32 | miss | E-74 vs E-47 (same product) | 0.855 | literals | What does error E-74 mean on the WashPro 7 kg Washing Machine? | What does error E-47 mean on the WM-700 washing machine? |
| c33 | miss | battery life vs charging time | 0.868 | - | How long does the AeroBuds Pro battery last? | How long do the AeroBuds Pro take to charge? |
| c34 | miss | cabin vs checked luggage | 0.915 | - | Can I take the PowerBank 20K on a plane? | Can I put the PowerBank 20K in checked luggage? |
| c35 | miss | student vs senior | 0.827 | - | Is there a student discount? | Is there a senior discount? |
| c36 | miss | pair vs reset | 0.767 | - | How do I pair AeroBuds Pro with my phone? | How do I reset my AeroBuds Pro? |
| c37 | miss | return window vs warranty | 0.779 | - | What's the return window for an opened power bank? | What's the warranty on a power bank? |
| c38 | miss | 30 vs 15 days | 0.962 | literals | Can I return opened headphones within 30 days? | Can I return opened headphones within 15 days? |
| c39 | miss | RAM vs storage | 0.927 | - | How much RAM does the NoteBook 14 have? | How much storage does the NoteBook 14 have? |
| c40 | miss | panel vs other parts | 0.846 | - | How long is the warranty on TV panels? | How long is the warranty on TV remote controls? |
