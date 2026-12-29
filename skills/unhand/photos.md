# Read photos of a handwriting

For each photo:

1. Look at it. Write what it says to a UTF-8 text file, **one text line for each written line**, exactly as written, with its mistakes and punctuation. If `wait` named a practice text, start from it and check that the user kept the lines. Leave out vowel marks and tanween.
2. If you cannot read a word, ask the user what it is. Do not guess.
3. Run `read PHOTO --text FILE --name NAME`. If the photo shows anything besides the page, pass `--crop x,y,width,height` in pixels of the original photo.
4. If the written lines slope or curve, or the page has tables, side notes or crossed-out words, start **every** text line with a path through the middle of its small letters, in pixels of the original photo:

   ```
   [20,290 420,310 905,350] including instruction sets, addressing modes
   [52,258 168,262] element
   ```

   Two to five points are enough. A table cell is a line of its own. Writing without a path is ignored, so leave out crossed-out words and symbols that cannot be typed. Draw your paths on a copy of the photo and look at it before you run the tool.
5. Read any `skipped` lines in the output, then open the `sheet.png` it names. Each piece has a number and `?` means unsure. Every letter of a piece has its own color: the first is red, then blue, green, orange, purple; grey marks are ignored. If many pieces are wrong, the text and the photo do not match: fix the text or the crop and run it again. Reading the same photo and crop again replaces its old pieces.
6. A line of separate signs, such as `2 + 5 ≤ π`, is written with a space between the signs. The tool then cuts at the gaps, so a sign may have several parts.

If the photos have only equations, digits or a few words, read them, then tell the user in the chat that full lines of text are needed, a page for each language. The page says so too.

Good photos: from straight above, in even light, dark pen, space between the lines. Two or three photos with different words are a good start, and more give each letter more shapes.

Check the sheet yourself before you ask the user anything. For joined Arabic, compare the colors with the letters. If the name is wrong, `fix ID --text ...`. If the piece is smudged or crossed out, `fix ID --skip`. If the name is right but the colors split the letters badly, which is common where letters sit on top of each other (لمـ لحـ نهـ), `fix ID --whole LETTERS` names the badly split ones: they are then used only when the whole piece is written, and the good letters of the piece stay in use. Without letters it counts for all of them.

**After an Arabic photo, run `look --forms --name NAME`** and open every picture it names. Each row is one letter form (alone, start, middle, end), cut out as the writer will use it. This is where most wrong words come from. If a letter carries a bit of its neighbour, lost a part, or reads as another letter, run `fix ID --whole LETTER`, or `fix ID --skip` for a piece of one letter. Then `write` a paragraph of ordinary Arabic with `--preview` and read it.

When all photos are read, run `ready --name NAME`. The page then asks the user only about rare or unclear letters. If the photos cannot be used, run `problem "why, in the user's language" --name NAME`.

When the user says a letter came out wrong, run `look LETTER --name NAME`, open the picture, and drop the bad samples with `fix ID --skip`. A spare sample takes the place of a dropped one.

Without a page, `accept` replaces the questions, and `show --name NAME` lists the missing letters.
