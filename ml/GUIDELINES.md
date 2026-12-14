# Sentence labelling guidelines

One label per sentence: which card in `BirdDetail.svelte` should show it.

| Label | Meaning |
|---|---|
| `voice` | Describes **how the bird sounds**: calls, song, notes, transcriptions ("a harsh *kek-kek*"), mimicry, duetting, non-vocal sounds (drumming, wing whirr), when/where it sings *if the sound itself is the subject*. |
| `appearance` | Size, shape, plumage, colours, bare parts, sexual/age differences, moult, field marks, measurements. |
| `habitat` | Where it lives: range, distribution, elevation, habitat type, migration routes and wintering areas as places. |
| `behaviour` | What it does: diet, foraging, breeding, nesting, eggs, social behaviour, flight, migration as behaviour, predators. |
| `other` | Taxonomy, etymology, naming, subspecies lists, conservation status, threats, population numbers, human/cultural relations, anything else. |

## Rules for the hard cases

1. **Voice wins ties.** A sentence that describes the sound *and* something else is `voice`
   ("Males sing a fluty warble from exposed perches at dawn" → `voice`; "Greenish-brown above, it
   is named for its simple chiff-chaff song" → `voice`). The voice card is the one the app cares
   most about; recall matters.
2. **The sound must be described, or vocalising must be the subject.** Either is enough:
   - Described: a transcription (*kek-kek*), a quality (harsh, fluty, descending), a comparison
     ("like stones knocking together", "jackal-like").
   - Subject: how vocal it is, when or why it sings or calls, dialects, mimicry, duetting, song
     learning, how nestlings beg vocally ("They become much less vocal during breeding" → `voice`).
   - A **mere mention** in a list of other acts is *not* voice; label by the main subject.
     "A male attracts a female through song and a display involving raising the crown" →
     `behaviour`. "Courtship involves the male calling from the nest site" → `behaviour`. But add
     a description and it flips: "…with an open beak and a 'strangled' low song" → `voice`.
   - "The X has a distinctive call" (voice is the whole point) → `voice`. "It differs from the
     waxwing in colour, size and a very different flight call" (voice is incidental) → by the
     main content.
3. **Naming.** "It is called the …" / "so-called" → `other`. Bird names containing *song*,
   *laughing*, *trumpeter* etc. → label by the rest of the sentence. A name *explained by the
   call* is `voice` only when the call is described ("named for its 'tink, tink' alarm call,
   which suggests a hammer on an anvil"); if the call is only implied ("named after the sound of
   its call") → `other`. Etymology sections → `other`.
4. **Continuation sentences** whose meaning hangs on the previous sentence ("It is variable in
   pitch…", "This appears to maintain the pair bond", "They are accompanied by tail fanning")
   take the topic of the passage they continue. The section name is the best clue to that.
5. **Non-vocal sounds** — drumming, wing whistle, wing whirr, a flock's whoosh, bill clapping —
   are `voice`. Hearing (auditory response time) is `other`. Vocal anatomy (syrinx size) inside
   a song passage is `voice`.
6. **Other taxa.** A **subspecies of this species** → label by content (its plumage →
   `appearance`, its song → `voice`). A related **separate species**, including former subspecies
   since split, described in a taxonomy section → `other`. An ID comparison with a confusion
   species ("the female gadwall has an orange-lined bill…") → `appearance`.
7. **Range vs habitat vs behaviour.** Habitat types, range, vagrancy, breeding records outside
   the usual range, and seasonal ranges with places named ("a summer visitor, migrating to
   equatorial Africa") → `habitat`. Migratory status, residency, irruptions, dispersal and the act
   of moving ("Most of the population is migratory", "Young disperse up to 5,000 km") →
   `behaviour`. Introduction history ("released in Portland in 1889") → `other`.
8. **Openers.** "The X (*Genus species*) is a [kind of bird] in the family Y…" → `other`, even
   with a range or size clause attached.
9. **Eggs, nests, nest sites, clutch size** → `behaviour`, even if egg colour is described.
   Lifespan, survival rates and other life history → `behaviour`. Predators and parasites →
   `behaviour`.
10. **Juvenile/immature plumage, measurements, weights** → `appearance`.
11. **Conservation status, population, threats, disease, toxicity, genetics, culture, folklore,
    poems, human uses, citations** → `other`, including cultural references to the song.
12. **"Note"** in the sense "Note that…" → not voice.

## Fields in `gold.jsonl`

`id`, `code`, `title`, `section`, `parent`, `stratum`, `text`, `heading_label` (what the headings
alone said, may be null), `kw_voice` (whether the app's keyword heuristic fires),
`label` (the gold label), `note` (optional, why a non-obvious call was made).
