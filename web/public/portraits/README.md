# Seimas portraits

All 140 individual records in LRS vote -60069 (2026-09-17) have a local
`<asmens_id>.jpg`. The roster comes from the Seimo kanceliarija XML service
`ad_sp_balsavimo_rezultatai` (CC BY 4.0). Eight additional portraits cover the remaining members in the local term roster (148 total).

These are candidate portraits filed with Lithuania's Central Electoral Commission
(VRK) for the 2024 Seimas election. See sources.csv for the ID mapping.
Substitute vrk_candidate_id for ID in these URLs.

- https://www.vrk.lt/statiniai/puslapiai/rinkimai/1544/rnk1870/kandidatai/KandidatasAnketa_rkndId-ID.html
- https://www.vrk.lt/statiniai/puslapiai/rinkimai/1544/rnk1870/kandidatai/kandImg/photo_ID.jpeg

138 thumbnails came from [OpenSeimas](https://github.com/prekyba3000-bit/OpenSeimas/tree/9222a572f406de2ce24581a2a468a7dcd7624a64/Seimas.v2/dashboard/public/portraits).
50482, 84626 and the eight additional portraits were resized directly from VRK. All photo IDs were checked
against VRK candidate pages. The two name variants are Jaroslav Narkevič
(12253 in the LRS member roster) and Dalia Asanavičiūtė (84599, district 71).

The UI uses field 8 in each linked 2024 VRK candidate form. Only one
explicit “Iki dabar” entry qualifies as declared membership at filing.
131 forms have one such entry. The remaining 17 use nomination information
where available. These declarations do not establish later membership.

## Use

These are the official candidate photos that VRK published. Seimoteka shows them
only to identify members of the Seimas, who are public officials, beside their
public voting record. The CC BY 4.0 licence of the LRS roster does
not cover the photos.
