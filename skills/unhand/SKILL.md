---
name: unhand
description: Learns a person's own handwriting from photos of their writing, Arabic or English, then writes any new text, tables, equations, math signs and diagrams in that handwriting, in a local web page with a preview and as a PDF. Use when the user wants to open unhand, sends photos of their handwriting and wants it saved, asks to write or print text in their own handwriting, wants a handwritten-looking page or letter from typed text, or wants to add samples or another handwriting.
license: AGPL-3.0-only
---

# unhand

The user works in a page on their own computer. You do the part a program cannot: read their photos. The user has the last word, but do not make them check hundreds of letters.

Run `scripts/unhand.py` from this skill's folder with `python3`, or `python` or `py` on Windows. It needs `numpy`, `opencv-python-headless` and `pillow`; if one is missing, ask before you install it. With `pymupdf` as well, the page reads typed PDF files by itself, in a moment; without it every PDF comes to you.

## Whose handwriting

Learn a handwriting only if it is the user's, or its owner agreed. If you cannot tell, ask once. Do not copy signatures, and do not make a document meant to pass as written by someone else. Never promise that nobody can tell the page was made by a computer.

## 1. Open the page

Do this first, whatever the user asked for:

1. Run `app` in the background. It opens the page in the browser and prints its address. The page starts in English and remembers the language the user picks at its top, so do not set it. Use `--lang ar` or `en` only if the user asks you to change it. If a page is already open, it opens that one again.
2. Run `wait` in the background too. While it runs, the page knows you are there. If your shell cannot notify you when a command ends, run `wait --seconds 500` in the foreground and repeat it.

The page does the rest: the first time it asks for photos and a name, later it lists the saved handwritings and offers a new one. There the user answers about unclear letters, sees which letters and signs are missing, writes the text, chooses what stands in for a missing sign and how tidy the writing is, colors, aligns and moves words, and saves a PDF or photos of the pages. Every document is saved by itself and listed on the first screen. It also offers three ready handwritings, `sample-arabic`, `sample-arabic-2` and `sample-english`, for a user who has no photos yet. They belong to other people, so do not add the user's photos to them. If the user already sent photos in the chat, tell them to add the same files in the page, or read them from the chat as in step 2 and skip the page.

`wait` ends when the page needs you and prints what to do. **After each job, run `wait` again**, until it says the page was closed.

- *Photos to read*: do step 2 for each one.
- *Text of a file*: the user picked a picture, a scan or a PDF the page cannot read, and **waits at a locked text field**, so do only this and do it fast. Open all the pictures it names in one step, and in the next step send the text: `text -` takes it from the input, `text FILE` from a UTF-8 file. Do not write a test page or check anything in between. Equations go as LaTeX between `$` signs, tables as rows, with the notes for lines and pages (see step 3). Keep the layout of the original: which lines are centered or on the other side, the numbers of lists, and where a page ends on purpose. Tell the user about drawings or graphs, which are left out; the page can add each one from a picture of it.
- *Words in a picture of a diagram*: the page drew the lines by itself and needs only the words. Open the picture and send one line for each, as `wait` shows: `left,top,right,bottom words`, or only `-` if there are none.

The line at the bottom of the page shows the user what runs now, your steps included.

## 2. Read photos

Read `photos.md` in this skill's folder before the first photo. It is long, so leave it when there are only texts to write.

## 3. Write without the page

The user normally writes in the page. If they want the PDF from the chat, ask for what they have not said: paper (`white`, `lined`, `grid`) and ink color. Put the text in a UTF-8 file and run:

```
write TEXT --name NAME --out page.pdf --paper lined --color blue --preview page.png
```

`--color` takes blue, black, red, green or `#rrggbb`. `--page` takes a4, a5, a3 or letter. `--spacing`, `--size` and `--margin` are in mm. A line of the text that is only `--- new page ---` or `--- صفحة جديدة ---` starts a new page, and empty lines are kept. `[center]`, `[left]` or `[right]` at the start of a line, in Arabic `[وسط]`, `[يسار]` or `[يمين]`, puts it there; `[at 40]` or `[عند 40]` starts the line 40% of the way from the left margin to the right one, and Arabic goes left from there; without a note a line starts on the side of its language. `--align left` or `right` puts every line on one side; by default Arabic starts on the right. A new run picks other letter shapes; `--seed N` repeats one. `--look` takes tidy, natural (the default) or hurried: how far lines, word sizes and edges stray. `--press` takes none, light, medium (the default) or strong: how much darker some words and letters are, as when the pen is pressed harder. `--photo page.jpg` also saves each page as a photo with paper and shadow, for sending; print the PDF, not the photo.

Look at the preview before you hand over the PDF. Read every word of it, Arabic most of all. If a letter looks wrong, run `look LETTER`, find the bad piece, fix it (`--whole` if only the split is bad) or skip it, and write again. If the tool says a letter has no sample, tell the user. Do not swap in another letter or change their text yourself; the page lets them choose a stand-in.

Equations go between `$` signs as LaTeX, `$$...$$` alone on a line is centered: fractions, powers, indices, roots, sums, integrals, limits, matrices, cases, accents and Greek letters. Plain x², √9 and ½ work too. A formula with Arabic letters runs right to left. Fraction bars, roots, large brackets and arrows are drawn with the pen width of the user; every other sign needs a sample.

Tables are rows under each other, two or more, with the first one for the headings: `| No. | Voltage |`, then `|---|---|`, then `| 1 | 2 V |`. A cell may hold a formula; write `\|` for a bar inside a cell. The lines are drawn with the pen width of the user. A cell with only `[<]` is merged with the one before it, and a cell with only `[^]` with the one above; a plain `<` or `^` is written as a sign.

`~~wrong~~ right` crosses a word out, each time in another way. `[box]` or `[مربع]` at the start of a line frames it by hand. Lines between `[align]` and `[/align]` get their `=` signs under each other. `# ` at the start of a line makes it a title and is not written itself.

`--fit-pages N` changes size, spacing and margins a little so that the text fills N pages, or says that it cannot. `--diacritics` writes Arabic vowel marks, `--pen-rules` colors titles, questions and equations, `--fatigue` lets the writing loosen towards the end, `--quality` takes print, balanced or compact.

## Privacy

Handwriting is personal. It is kept in `~/.unhand/NAME` on this computer, and the documents of the page in `~/.unhand/.papers`, the text of pictures you read in `~/.unhand/.read`, so that the same file is not read twice. The page can also read photos without you, through Gemini, OpenAI, Claude or Ollama, if the user enters a key in its settings. Those photos go to that service, so say so if the user asks about it, never enter a key for them, and never read or print `~/.unhand/.secrets.json`. Do not upload a handwriting, commit it or put it in a project folder. `delete --name NAME --yes` removes it, only when the user asks.
