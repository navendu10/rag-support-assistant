# Semantic cache: check on near-misses not used for tuning

10 pairs from `data/golden/cache_cases_check.jsonl`, written after the threshold was fixed at 0.97. Written by `python scripts/cache_cases.py --check`.

- Rewrites: 17 uncached model calls.
- At 0.95: 0/10 wrong hits.
- At 0.96: 0/10 wrong hits.
- At 0.97: 0/10 wrong hits (configured).

| id | why | similarity | blocked by | first (rewritten) | second (rewritten) |
|---|---|---|---|---|---|
| n01 | sealed vs worn | 0.928 | - | Can I return a sealed SmartWatch Fit 2? | Can I return a SmartWatch Fit 2 I've already worn? |
| n02 | standard vs express (cost, not time) | 0.839 | - | Is standard delivery free? | Is express delivery free? |
| n03 | damaged on arrival vs by the customer | 0.914 | - | Can I return an item that arrived damaged? | Can I return an item I damaged myself? |
| n04 | original delivery vs return postage | 0.888 | - | Do you refund the original delivery charge when I return something? | Do you refund the cost of sending a return back? |
| n05 | refund vs replacement | 0.901 | - | How long does a refund take after my return is accepted? | How long does a replacement take after my return is accepted? |
| n06 | India vs US (region) | 1.000 | scope | Can I return an opened laptop? | Can I return an opened laptop? |
| n07 | 100 vs 50 (numbers) | 0.898 | literals | Is there a discount on orders over 100 dollars? | Is there a discount on orders over 50 dollars? |
| n08 | change the password vs factory reset | 0.881 | codes | How do I change my XR-2000 Wi-Fi Router's Wi-Fi password? | How do I factory reset the XR-2000 Wi-Fi Router? |
| n09 | before vs after shipping | 0.950 | - | Can I cancel an order before it ships? | Can I cancel an order after it has shipped? |
| n10 | marketplace seller vs VoltCart | 0.828 | - | Does the warranty apply to items sold by marketplace sellers? | Does the warranty apply to items sold by VoltCart? |
