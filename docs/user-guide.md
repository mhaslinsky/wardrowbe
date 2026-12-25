# Using Twill

Twill keeps photos of your clothes, suggests outfits, records what you wear, and helps you decide what to buy. Start with a few everyday pieces, then add more of your wardrobe as you go.

This guide uses the English interface names. Open your Twill address in your phone or computer's browser. Your server operator supplies the address and sign-in access.

## Sign in and get started

1. Your Twill address and the installed app open straight to **Today**, or to the sign-in screen when you are signed out. Follow the sign-in screen. Depending on the server, this opens a sign-in provider or continues through a sign-in proxy. Follow that provider's instructions; an email code is not required on every installation. A development installation instead asks for an email and display name.
2. The setup runs in this order: Welcome, Location, Style, First Item. Use **Skip for now** for optional steps you want to return to later.
3. Set your location for weather-aware suggestions. Choose favorite colors, colors to avoid, and how strongly you prefer different styles.
4. Add a first item, then choose **Go to Dashboard** to reach **Today**. You can change your preferences later under **Settings** in **More**.

If the browser signs in as another account, for example in a second tab, an open tab starts over and shows only that account's wardrobe.

Sources: [sign-in page](../frontend/app/login/page.tsx), [onboarding page](../frontend/app/onboarding/page.tsx).

## Find your way around

On a phone, the bar at the bottom has **Today**, **Closet**, **Build**, **History** and **More**. On a computer, the bar at the top has **Today**, **Closet**, **Wishlist**, **Build**, **History**, **Inspiration**, **More** and **Search**. The current place is marked; the page of one outfit marks **History**. **Search** opens **Closet** with the cursor in the search box.

**More** has two parts. **Places** lists every other page: **Suggest Outfit**, **Outfits**, **Trips**, **AI Learning**, **Analytics**, **Clear out** and **Outfit selfie**. It also lists **Wishlist** and **Inspiration**, on a computer too. **Settings** has a page each for **Look**, **Colors**, **Fit**, **Washing**, **Suggestions**, **Preview photo**, **Account** and **Notifications**. This guide writes them as **Settings > Colors** and so on. The arrow beside the title of a settings page, **Trips**, **AI Learning**, **Analytics**, **Clear out** or **Outfit selfie** goes back to **More**; on a phone, **Inspiration** has it too. At the bottom, use **Language** to change the language and **Sign out** to leave.

## Choose how the app looks

Open **Settings > Look**.

1. Under **Mode**, choose **Light**, **Dark** or **System**. **System** follows your device.
2. Under **Accent color**, choose **Orange**, **Gold**, **Green**, **Teal**, **Blue**, **Violet**, **Pink** or **Mono**.

The change applies at once and is saved on this device only.

Clothes stand on a light gray in **Light** mode and on navy in **Dark** mode.

## Add and organize your clothes

### Browse the closet

**Closet** shows your pieces two across with brand, name and how often each was worn, most worn first. **View 2** at the top switches to three across and back, and the device remembers it; on a computer there are always five across. On a narrow phone, **View** is in the **⋯** menu. More pieces load as you scroll, and **Load More** loads them by hand. Opening a piece keeps your place, and so does **Back** from another page. Opening **Closet** from the bar, also while you are on it, or changing the order, a filter or the search, starts at the top. On a phone, while **Filter** is open, a line shows the search words with **×** to drop them.

On a phone, **Wishlist** shares the title line, each title with its count; on a computer the title line names only **Closet**, and **Wishlist** is in the top bar. Below it, **All**, **Layers**, **Tops**, **Bottoms**, **Shoes** and **Extras** narrow the list to one group. On a phone, **Search** and **Filter** sit at the bottom. On a computer, the search box and the filters stand in a column beside the pieces, with the number of matching pieces and **Clear** under them.

On a phone, **Filter** opens over the lower part of the screen; the pieces above stay in sight, scroll, and change with each tap. **Show** with the number of matching pieces closes it. The filters are:

- **Sort**: **Most worn**, **Least worn** or **Newest**. Under **All**, **Most worn** lists layers, then tops, bottoms, shoes and extras, each most worn first.
- **Mood**: **Earth**, **Deep**, **Dark**, **Soft** or **Bright** ticks its colors in the chart. Tap it again to clear them. Changing one of the colors turns the mood off.
- **Color**: any number of colors; a piece in any of them matches.
- **Season**: **Spring**, **Summer**, **Fall** or **Winter**, by the weather a piece is for. Pieces for all seasons, or with none set, always match.
- **More**: the other sort orders, the clothing type, **Needs wash**, **Favorites** and **Archived**.

**Clear** removes the search, the group and every filter, and keeps the sort order, which the device remembers. **Back** from a piece or another page brings the filters back, and a copied address carries them. **Select all matching** uses the same filters.

A line under a piece says when it needs washing, is a favorite or archived (**Sell** or **Donate** when [Clear out](#clear-out-pieces-you-do-not-wear) archived it that way), how many copies are clean, or that it is queued or being analyzed (with **Cancel**) or failed (with **Retry** and **Dismiss**; a failed rotation shows only **Dismiss**).

To act on several pieces, open the **⋯** menu and choose **Select**. Tap photos or their checkboxes, then use the toolbar to select all, re-analyze, rotate, redraw, remove backgrounds, export or delete. A piece's name still opens it. After **select all matching**, if the number of matching pieces changes before **Delete** reaches the server, nothing more is deleted and you are asked again with the new number. If nothing matches any more, or the view changed meanwhile, a line says nothing was deleted. A large delete runs in batches; if a later batch is refused, the line says how many were deleted. If no clear answer comes back (a lost connection or a server error), the line says how many are known to be deleted and that the rest is not known, and the list is read again. The selection cannot be changed while a delete runs. Choosing **Closet** in the bar ends selecting. The **×** in the toolbar ends selecting.

### Upload photos

1. Open **Closet**, then the **⋯** menu, then **Add Item**.
2. Use **Single Item** for one piece or **Bulk Upload** for several photos. Photograph one garment at a time, with its shape and color visible. Uploads accept JPEG, PNG, WebP, and HEIC/HEIF.
3. For a single item, you can enter its name, brand, notes, type, and primary color. Leave the type empty to let AI detect it.
4. Keep the browser tab open until uploads finish. Uploading and AI analysis are separate steps: after upload, items can still be queued or analyzing.
5. Open **View queue** for AI analysis progress and failures. Each failed analysis has its own **Retry** button. AI analysis needs a working service configured by the operator.

Failed uploads appear separately in the upload indicator. It offers **Retry** and **Retry all** only for retryable failures. For an oversized, unsupported, duplicate, or invalid file, address the reported problem before uploading again: resize it, choose a supported format or valid photo, or check the existing wardrobe item.

Bulk upload also offers a checkbox to skip AI analysis. Those items start with placeholder details that you can edit yourself.

Photo previews in **First Item**, **Single Item**, and **Bulk Upload** show the whole photo, including tall pieces such as coats and pants.

### Find and correct an item

Choose **Search** and type a few words, such as **blue t-shirt** or **j crew cords**. Every word has to be in the item's name, brand, type, subtype or colors, in any order. Common other words work too: **tee** finds t-shirts, **pants** also finds chinos, cords, jeans and trousers, **blue** finds navy and **green** finds olive. Notes are searched for the text exactly as typed. Pieces found only by their notes come last. In the filters (**Filter** on a phone, the column on a computer), narrow by color, season, clothing type or favorites, and change the sort order to find recently added or less-worn pieces. **Clear** clears the search, the group and every filter, and leaves the sort order unchanged. With only a search active, close the search box to clear it.

Open an item, choose **Edit item**, correct its details, then save. Add useful fit information to **Notes**, such as “roomy through the waist” or “sleeves run short.” Correcting an incorrect type or color improves future suggestions and previews. Changing a type between one that counts toward the outfit and one that doesn't, by you or by the AI, regroups the outfits holding the item, worn and rated ones too. Ratings, notes and **Never** marks move along. When you change the type yourself, a line says how many outfits were combined or split; nothing shows a change the AI makes. Changing the type back does not restore everything a merge dropped. If another change is running, nothing is saved: try again.

Under **AI tags** in **Edit item**, you can fix the pattern, material, formality, fit, styles, and seasons the AI picked. You can also add or change a **Secondary color** and **Tertiary color** after the primary color. Changing the primary color keeps the other colors in order behind it. Your changes stay if the item is analyzed again. Changing the type clears a subtype that belongs to another type. A tag value from before the current list is kept when you save, but a new value not on the list shows an error. Pick the value again and save.

Bottoms show a **Leg length** (short, cropped or full length) and socks a **Sock height** (no-show, ankle, crew or long). Skirts show no leg length. Twill guesses both and marks a guess with **Automatic**. The guess comes from the name, type, subtype and notes, and for bottoms also from the **Fit** tag (**Cropped** counts as cropped) and a size such as "Size: 38x30" or "feels like 38x30": when its second number is at least 1 inch shorter than the inseam in your measurements, the piece counts as cropped. To correct a guess, choose **Edit item** and pick another value; it stays if the item is analyzed again. Pick **Automatic** to go back to the guess.

Suggestions match socks to the rest of the outfit. Cropped bottoms, boots and dress shoes get crew or long socks. Shorts with low sneakers get no-show or ankle socks. If the AI picks a pair that doesn't fit, Twill swaps in a pair that does and can be worn that day. A pair you asked for always stays, and so does the outfit when you have no pair that fits. When Twill can't tell a length, it changes nothing.

**Re-analyze with AI** in the item dialog only fills empty tags. To let the AI redo its earlier guesses (for example, after adding a better photo), choose **Re-analyze and replace AI tags** and confirm with **Re-analyze and replace**. Tags you edited yourself are kept, as are the type and primary color you picked when adding the item. Edits and picks made before Twill began recording them can still be replaced. If AI analysis is disabled, a message says **AI analysis is turned off** and nothing changes. Archived items can't be analyzed again.

For previews to read a garment size, put it on a separate line in Notes as `Size: M` (using the actual size).

If you own several identical copies of a piece, such as three pairs of the same socks, set **Quantity** (1 to 99) in **Edit item** and keep one wardrobe item for all of them. The wardrobe card and the item dialog then show how many copies are clean (for example, **2 of 3 clean**). Raising the quantity adds clean copies, and lowering it never leaves more clean copies than you own. Glasses have no quantity. See [laundry](#keep-laundry-up-to-date) for how copies are counted.

Turn on **Indoor only** in **Edit item** for pieces you only wear at home, such as sweatpants or loungewear. Wherever Twill picks clothes for you, it uses them only for the **Lounge** occasion: outfit suggestions, scheduled outfits, trip plans, **What would I wear it with?** and inspiration matches. One exception: a piece you pick under **Build around a piece** is always used. On the web, an occasion picker shows **Lounge** only when it's already your saved default, **Trips** never offers it, and Inspiration always plans for a casual occasion.

The item dialog's **Used in** section lists the outfits that include the item, with the date each was last worn or planned (or **Saved** for a saved outfit with neither). Each outfit appears once, even if it was suggested or worn on several days. The list also has any outfit you once wore the item with, such as socks. Outfits that include a piece still on your **Wishlist** are left out. Select one to open it, and use **Load More** when the list is long.

Below it, choose **Wear with or never with** to set a rule for the item. Pick **Wear with** or **Never with**, then tap a piece. To name a whole type instead, choose the type first, such as **Belt**, then **Belt (any)**. Any piece can have rules, underwear included: to keep a set together, open the bra and pick the panties under **Wear with**. Once there is a rule, the section is called **Rules** and the button **Add a rule**. **Wear with** pieces worn in the same place, such as two ties, are alternatives, listed under **Any one of these**. A **Never with** rule works both ways, so it also shows on the other piece, with **Set on that piece**. A **Wear with** rule shows only on the piece you set it on. The **X** removes a rule wherever it was set, and **Undo** puts it back. Archived pieces are marked **Archived**; a **Wear with** rule for one waits until you restore it. See [what suggestions do with rules](#suggest-an-outfit) and [what Build does](#build-an-outfit-or-use-a-saved-one).

Beside the item's name are **Toggle favorite**, **Edit item** and **More actions** (the three dots). **More actions** creates an outfit with the item, rotates or replaces its photo, removes a background, splits the photo and retries AI analysis. You can also choose a primary image in **Edit item**, and delete the item at the bottom of the dialog. Deletion asks for confirmation and cannot be undone. If another change to your outfits is running, nothing is deleted: try again. A bulk delete counts such an item as failed. An item you have worn, or that is in an outfit you have worn or rated, cannot be deleted: it can only be archived, so your history and ratings stay complete. Twill says why and offers **Archive**; nothing is archived until you choose it. When you delete several items and some can only be archived, a summary shows how many were deleted, how many can only be archived and how many failed. Choose **Archive all** to archive the ones that cannot be deleted. To find archived items, open **Filter** on a phone, or use the column on a computer, then open **More** and choose **Archived**, then choose **Restore** on an item to bring it back. Restoring an item also clears a **Sell** or **Donate** answer you gave for it. The **Archived** view has no export, and its bulk actions are limited to deleting. An item you archive, restore or delete leaves your selection. If **Archive all** cannot archive some items, they stay selected so you can try again. **Delete** leaves alone any selected item that no longer matches the view you are in, and says how many. Deleting any other item takes it out of the outfits that held it and drops their AI previews. An outfit left with the same main pieces as another is combined with it, and the combined outfit is marked **Never** only if that was chosen after its last wear and after a 4 or 5 rating. Any other outfit that loses a main piece loses its **Never** mark, and an outfit left with no pieces is deleted.

Use **Rotate left** or **Rotate right** under **More actions** to turn a photo 90 degrees. The photo updates without a page refresh in the item and outfit dialogs.

### Clean up a clothing photo

**Remove background** cuts out the garment. The cutout is see-through, so the piece stands on the page without a white box, in dark mode too. It runs in the background: the photo shows **Removing background...** and updates when the cutout is ready, and you cannot start it again while the item is processing. **Undo background removal** restores the original. It applies to the main photo: after you make another photo primary, it is no longer offered for the one you replaced. While a background removal or bulk rotate is running on an item, rotating it, replacing its photo, and **Undo background removal** fail until the job finishes. Background removal needs the server's local image model or a configured HTTP provider.

**Redraw photo** generates a new garment image and selects it automatically on success. Compare the versions in the photo gallery and check the colors and garment details. Tap **Redrawn** to switch back to the original; **Use redrawn** then selects the saved redraw again. **Use original** appears after other photo edits when the original is available. If a redraw fails, check the item before using **Retry redraw**.

You can select several wardrobe items for bulk actions, including redraw. The confirmation warns that each selected photo may incur an AI charge. Paid retries can incur another charge; include them only when you intend to retry those photos. Redraw requires an image model, an API key, and background removal configured by the operator.

Choose **Glasses** as the item type to clear its wash status and keep it out of outfit suggestions and laundry. For glasses you own, turn on **Always wear in previews** in the item editor to include them in every outfit preview.

Long bottoms have their own types: **Chinos**, **Trousers** (slacks and dress pants), **Joggers**, **Sweatpants**, and **Jeans**. Use **Pants** for anything else, such as cargo pants. **Leggings** and **Overalls** are bottoms too. Overalls are worn over a top. An outfit gets only one bottom. When an item has no formality set, suggestions treat trousers as dressier than chinos and joggers and sweatpants as very casual. New uploads are tagged with these types; change older items with **Edit item**.

**Camisole**, **Bodysuit**, and **Sweatshirt** are tops, and an outfit gets only one of them or another top. **Heels** and **Flats** are footwear, **Poncho** is an outer layer for rain, and **Watch** is an accessory. Items you already own keep their type: a watch band saved as **Accessories** stays that way unless you change it in **Edit item** or run **Re-analyze and replace AI tags**.

Choose **Robe** for loungewear. Robes stay out of outfit suggestions and buying-check outfit ideas. You can add them to a manual outfit and its preview. The default wash interval is three wears, adjustable in **Settings > Washing**.

Sources: [upload form](../frontend/components/add-item-dialog.tsx), [accepted image types](../frontend/lib/image-types.ts), [closet screen](../frontend/components/look/closet/closet-screen.tsx), [item dialog](../frontend/components/item-detail-dialog.tsx), [outfit preview dialog](../frontend/components/outfit-preview-dialog.tsx), [English wardrobe labels](../frontend/messages/en/wardrobe.json), [redraw controls](../frontend/components/photo-redraw-controls.tsx), [redraw service](../backend/app/services/photo_redraw_service.py).

### Split a photo of several garments

If one photo shows several garments, open the item and choose **More actions** (the three dots beside the item's name), then **Split photo**. The AI looks for each garment and draws a numbered box around it. Drag a box to move it, drag a corner to resize it, use **Add a box** for a garment it missed, or remove a box you don't want. Then choose **Create 1 item** or **Create N items** (matching your box count) to make a new wardrobe item from each box. Each new item gets its own photo and is tagged like a normal upload. The original item is archived: its photo is kept but hidden from your wardrobe, not deleted. **Cancel** closes the dialog without changing anything.

You can draw up to 8 boxes, capped at the server's bulk upload limit. When AI analysis is off, no boxes are drawn automatically, but you can still add them by hand. Archived items have no **Split photo** action, and it is disabled while background removal or rotation is running. Items you're only considering can't be split. Finding garments uses one AI call, and each new item is analyzed like any other upload.

Sources: [split dialog](../frontend/components/split-photo-dialog.tsx), [split endpoints](../backend/app/api/split.py), [item dialog](../frontend/components/item-detail-dialog.tsx), [English wardrobe labels](../frontend/messages/en/wardrobe.json).

### Clear out pieces you do not wear

**More > Clear out** asks about up to five pieces a visit that have no wear logged. Each card shows the piece and the date since when nothing is logged: the day you added it (or bought it, if it came from your Wishlist) or the start of your log, whichever is later.

1. Choose **Keep**, or flick the picture right, to keep the piece. Choose **Wear it more** to open **Suggest Outfit** with it.
2. Choose **No**, or flick the picture left, to say why: **I wear it**, **Saving it**, **Doesn't fit** or **Not my style**.
3. After **Doesn't fit** or **Not my style**, choose **Sell**, **Donate** or **Keep**. **Back** returns to the question before.

With a keyboard, the left and right arrows on the picture do the same as the flicks.

**Sell** and **Donate** only archive the piece; Twill does not list it for sale. To bring one back later, open **Archived** in the closet and choose **Restore**. **Undo** takes back the last answer and shows its card again. If an answer cannot be saved, the card stays and **Could not save** appears. A piece deleted or archived elsewhere is skipped, with **No longer in your closet**. Twill asks about a piece you did not archive again after 90 days, after 30 for **Wear it more** and after 180 for **Saving it**.

Sources: [clear out screen](../frontend/components/look/clear-out.tsx), [clear out service](../backend/app/services/clear_out_service.py).

### Export your wardrobe

1. Open **Closet**, then the **⋯** menu, then **Export**. If you selected items, choose **Export** in the selection toolbar.
2. If you selected items, choose the selection or **Everything shown**. With no selection, the export uses the current filtered view.
3. Pick **AI assistant skill (SKILL.md)**, **Markdown catalog**, **Plain text**, or **JSON data**.
4. Choose **Download** to save the file or **Copy** to copy its contents.

Exports include active, owned clothes. The skill, Markdown, and JSON include item notes, sizes, indoor-only status, and quantities. Plain text gives a short entry per item.

**JSON data** contains the export date and item count. Each item has a catalog section, name, type, subtype, brand, colors, pattern, material, styles, formality, seasons, fit, size, indoor-only status, quantity, description, notes, favorite status, wear count, and last-worn date.

For the skill and JSON formats, clear **Include my style preferences and sizes** to leave out your profile. Open a catalog in a text editor, or add `SKILL.md` to an assistant that supports skills.

## Today

**Today** shows one outfit at a time as a large picture, with the current temperature, the day's high, the outfit's name and how many pieces it has. The pieces are listed below it, or beside it on a computer. **1 of 3** counts the suggestions still open for today; an outfit you planned comes first and says **Planned**. If the weather is missing, choose **Set location**.

- **Wear this** logs the outfit for today. **Not today** passes on it and shows the next suggestion. You can also flick the picture: right is **Wear this**, left is **Not today**. A short drag springs back. With a keyboard, select the picture and press the right or left arrow key.
- **Undo** appears after either answer and steps back one answer at a time, for as long as the page stays open. Undo of **Not today** works on the same day only. While another outfit is logged as worn, it comes back once you undo that one. If the page cannot be refreshed after an answer, choose **Try again**.
- **Swap one** or **Swap a piece** replaces a garment and logs the outfit with it. **Rate** rates the outfit.
- **Never**, at the bottom on a phone and beside **Swap a piece** and **Rate** on a computer, asks once and cannot be undone. See what it does under **Suggest an outfit**.
- The large picture is your own photo of the outfit where there is one, even a photo from another day, unless you chose the AI picture under **Show on card**. The strip on top never shows a photo from another day.
- An outfit without a picture shows its pieces and **See it on me**. A picture is drawn only when you choose it, because each drawing uses your AI service. **Drawing your picture** stands over the outfit until it is ready. If a drawing fails, **Preview failed** stands there instead; over a drawn picture, select it to open the outfit and redraw. **See clothes on yourself** explains the reference photos it needs.
- With no open suggestion, choose **Get options**.
- Once you have logged an outfit, **Today** shows what you are wearing, with **Undo** on the picture. Right after **Wear this**, **Undo** is with the answer buttons instead. Any other outfit logged that day is named above the picture with its own **Undo**.
- **Get another idea** opens **Suggest Outfit**, where you can ask for new suggestions, plan tomorrow, build around a piece, pick one of your outfits or a past one, or **Replace** what you logged.

The strip on top shows the past six days, today and two days ahead. A narrow phone leaves out the oldest one or two. Select a past day's picture to open what you wore. Select an empty past day to log it on **Suggest Outfit**. Select a day ahead to plan it; a planned day shows its outfit. An outfit without a picture shows up to four of its main pieces. **Schedules**, notification channels and **Analytics** are under **More**.

### Plan a day ahead

Select tomorrow or the day after in the strip on **Today**. The arrows beside the day go further, up to 366 days ahead, and **Today** goes back.

- **Planned** shows the outfit for that day. Select it to open it, or choose **Remove**.
- **Suggestions** lists the open suggestions for that day. **Get options** asks for new ones, up to 7 days ahead. Once the day has all its options, **New suggestions** takes its place: it passes on the open ones, then asks for others. The planned outfit stays.
- **Your outfits** starts with saved outfits that are ready to wear, then lists the rest of **Outfits**. Search by name or occasion. Outfits with a piece you do not own, or marked **Never**, are left out.
- **Plan this** puts an outfit on the day, replacing the one planned before. A plan made from **Suggestions** keeps that card's pieces, such as its socks. A plan made from **Your outfits** takes the outfit's own pieces.
- **Build one** opens **Build** with the day filled in. Saving adds the outfit to **Outfits**, plans it, and brings you back to the day. If it cannot be planned, a message says why and the outfit stays saved.

Sources: [plan screen](../frontend/components/look/plan/plan-screen.tsx), [Today screen](../frontend/components/look/today.tsx), [outfit picture](../frontend/components/look/outfit-stage.tsx), [flick](../frontend/components/look/use-flick.ts), [week strip](../frontend/components/look/week-strip.tsx).

## Get outfit ideas

### Suggest an outfit

In **Settings > Suggestions**, under **Outfit options per day**, choose 1 to 5. Changes save automatically. Scheduled runs generate that many options with one notification, and **Get options** fills the chosen day to that number. **Default (1 scheduled, 3 on request)** preserves the original counts. If the AI returns fewer options, those options are saved.

1. Open **Suggest Outfit**, from **Get another idea** on **Today** or from **More**. Set your location in **Settings > Account** first if weather is missing.
2. Choose the **Occasion**. Under **Weather**, keep **Forecast** or choose another condition and temperature. To include a particular piece, choose **Build around a piece**.
3. Select **Get options**. It fills the day to its number of options. **New suggestions** passes on the open suggestions first, then asks for others; an outfit you planned stays. Once the day is full, only **New suggestions** is offered, so choose it after you change the occasion, weather or piece.
4. Each suggestion has **I wore this**, or **Plan this** for tomorrow. The plan keeps that suggestion's pieces. The button with three dots opens the reasons, the weather, the styling tip and the pieces with their layers, with **Swap a piece**, **Rate**, **Save**, **Not today** and **Never**. **Save** keeps the outfit under **Saved** on the **Outfits** page. Select the picture to open the outfit, where you can also choose **See it on me**. A new outfit from a suggestion or a schedule takes the AI's short title as its name; outfits you already have keep theirs, or stay unnamed. When outfits are combined, a name you typed is kept over the AI's title.
5. **Not today** passes on the option for that date. **Never** also keeps that outfit out of future suggestions. It withdraws the outfit's other open suggestions for today and later, including scheduled notifications not yet sent, and trip days that held it show **No outfit**. Wearing the outfit or rating it 4 or 5 stars allows it again but does not bring those back. Both ask **What was wrong?** Add an optional note, such as "too dressy for sweatpants", then confirm. Ctrl+Enter or Cmd+Enter also sends it. Later suggestions take the note into account. If you use Home Assistant, a dismissed suggestion also leaves the today view, and its "wore today" action logs today's suggestion with the pieces you still own.
6. The page lists only suggestions that are still open for the selected date. If a request leaves none open, it shows **No open suggestions**; if it adds none, **Nothing new this time**. If AI is off or down, you can still pick one of your outfits.

Integrations that write their own suggestions use `POST /api/v1/outfits/suggestions`. When the pieces that count are an outfit you marked **Never**, even with different socks, it answers 409 with `error_code` `OUTFIT_MARKED_NEVER` and the outfit's name in the message, and stores nothing. Wearing that outfit or rating it 4 or 5 stars clears the mark. When a "never with" rule keeps two of the pieces apart, it answers 409 with `error_code` `OUTFIT_BREAKS_RULE`, both pieces in the message and their ids in `item_ids`, and stores nothing. A missing "wear with" piece is not refused. An integration can read a piece's rules at `GET /api/v1/items/{id}/rules`; for a piece you do not own yet, such as one on your Wishlist, it answers 422 with `error_code` `RULE_PIECE_NOT_OWNED`.

An inspiration photo that matches such an outfit is saved and linked to it, with no suggestion.

For today, the page shows the current weather with the wind and a short tip. To try other weather, choose a condition under **Weather** and set the temperature. New suggestions then follow it instead of the forecast, for today or tomorrow, and need no location. Suggestions already listed stay as they are. Choose **Forecast** to go back.

Pieces marked **Indoor only** are suggested only for the **Lounge** occasion, which the web app shows only when it's your saved default. A piece you choose under **Build around a piece** is still used for any occasion.

Suggestions skip shoes and bottoms worn twice in seven days, except for pieces you include and those needed to keep at least four choices per category.

New suggestions follow the [rules you set on your pieces](#find-and-correct-an-item). Two pieces with a **Never with** rule are not suggested together: one of them is replaced or left out, and an option that cannot be fixed is dropped, so you may get fewer. A **Wear with** piece is added when it can be worn that day; otherwise the outfit comes without it. Pieces you asked for always stay. Suggestions made before you set a rule do not change, and an inspiration photo is matched without rules.

Suggestions aim for pieces at about the same level of dressiness, and options that mix very casual pieces with dressy ones are listed last.

### Recreate an inspiration photo

1. Set your location in **Settings > Account** first. Open **Inspiration** (on a phone, under **More**) and choose a **Photo or screenshot** of a look you like: JPEG, PNG, or WebP up to 10 MB.
2. Select **Recreate and save**. This requires working vision AI and current weather at your location. Twill matches the look against your clothes and saves the result.
3. Inspect the matched pieces and match percentages. **No match** means a part of the inspiration had no match; an **Added base layer** is shown separately.
4. Use **Open outfit** to inspect the saved outfit. Inspiration looks that match the same pieces can open the same outfit. Confirm **Delete** to remove the inspiration look and its image. The saved outfit stays in your wardrobe.

Inspiration uses what is already in your wardrobe, except pieces marked **Indoor only**. Review missing matches before using the outfit.

Sources: [suggest page](../frontend/components/look/day/day-screen.tsx), [inspiration page](../frontend/app/dashboard/inspiration/page.tsx), [inspiration service](../backend/app/services/inspiration_service.py).

## Save looks and record what you wore

### Build an outfit or use a saved one

1. Choose **Build**. The outfit lies in four rows: layer, top, bottom and shoes. Each row starts with the piece you have worn most.
2. Swipe a row to change its piece. On a computer, use the arrows. Swipe back past the first piece to leave the row empty. Pieces that need washing say **Needs washing**; archived pieces are not listed. If a chosen piece is archived or deleted, it leaves the outfit and **No longer in your closet** names it; while **Save** is open, nothing takes its place until you close it. **Could not check** names a piece the app could not look up, and the line goes once it can.
3. Choose the pin on a row to keep its piece where it is. A one-piece such as a dress takes the place of top and bottom. A suit goes in the layer row and takes the place of the bottom, so the top row stays. Neither is offered while the bottom is pinned. A bottom you add afterwards, such as tights under a dress, is kept and gets its row back.
4. Choose **+ Belt**, **+ Socks** or **+ Watch band** to open the typing screen on that kind; picking a piece takes you back to the rows, with the piece listed below them. **+ Watch band** lists watches and watch bands; an outfit holds one. Tap a piece below the rows to take it off.
5. Choose **Type a piece** to build by typing instead. The outfit is on top, and the next missing kind is marked; tap another empty kind, or **Extras**, to choose from it. Type words such as "blue t-shirt", then tap a match or press Enter to take the first one. A piece of a kind you already have, such as a second t-shirt, replaces it: choose **Undo** to put the old one back. A pinned piece is not replaced. Tap a piece on top to take it out. **Swipe instead** goes back to the rows with the same outfit and pins.
6. Choose **Save**, then pick an occasion. **Name** fills in by itself with a short name made from the pieces (from their colors and types if AI is off or slow); change it if you like. You can also **Plan for a day** up to a year ahead, which then shows in the strip on **Today**, or select **I wore this** to log it as worn, for today or a past day. With an occasion and at least one piece other than underwear, **Let AI finish this** can suggest additions.

When the socks you picked don't go with the rest, a small bubble says so above the socks: longer ones for cropped bottoms, boots and dress shoes, shorter ones for shorts with low sneakers. Tap it to see up to six clean pairs you own that fit, then tap a pair to swap it in. Without such a pair, only the sentence shows. A "wear with" rule for the socks you picked also keeps this bubble away. The close button hides it until you change a piece. While you type on a phone, it shows only when there is room for it above the keyboard. It is only advice: you can save at any time. If a length is wrong, [correct it on the item](#find-and-correct-an-item).

The same bubble tells you about the [rules you set on your pieces](#find-and-correct-an-item), before anything about socks. It names the piece that has the rule first. For **Never with**, the other name is the piece that doesn't belong; tap the bubble to swap it for one of up to six alternatives. For **Wear with**, the other name is the missing piece, or you get up to six to choose from; a tap adds one in place of what you wear there. When that takes a piece out, **Undo** puts it back. A pinned piece is not replaced until you unpin it. Rules never stop you from saving.

An outfit you have not saved is kept in this browser for a day, so you can leave the page and come back to it. It is kept for your account only: someone who signs in after you does not see it. **Start fresh**, under **Save**, clears it.

**See it on me** shows the pieces on screen on your photo before you save, while swiping or typing. It opens the picture you already have for these pieces, or draws one, which uses a paid AI call; swiping alone never does. While it draws, an empty frame says **Drawing your picture**. **Change pieces** goes back to the pieces, and you can keep changing them: a picture opens only for the pieces it was asked for. If you leave Build, the drawing shows again when you return with the same pieces. An out-of-date picture says why and is drawn again only when you choose **Redraw**. **Shown with other small pieces** means the belt, socks or other small pieces in the picture differ from yours. Without a body photo, a link takes you to **Settings > Preview photo**. While you change an outfit that holds a piece you have not bought, the button is off and a line says **Includes unbought items**. Saving keeps the picture with the outfit, and an outfit you only tried on is not listed anywhere.

If the counting pieces match an outfit you already have, saving reuses that outfit instead of adding another. A name you type replaces the old one; a name that filled in by itself is used only if the outfit had none. New notes are added below the existing notes.

**Outfits**, on the title line of **Build** and under **More**, shows your outfits as a grid. Each one has its picture (your own photo, else the AI picture if you chose it for the card, else its pieces), its name, how often you wore it, and its stars. A line says when pieces are in the wash. Tap an outfit to open its page. **View 3** and **View 2** switch between three and two across on a phone.

The words above the grid choose what it shows:

- **All**: each worn, rated, or saved outfit once.
- **Ready to wear**: those made of owned pieces that don't need washing.
- **To rate**: unanswered suggestions for outfits you haven't worn, rated, or saved.
- **Saved** and **Worn**: the outfits you saved, or wore.

**Search** finds outfits by name or occasion. Under **Filter**, choose **Replacements** for outfits where you swapped to another suggestion, wore a different piece instead, or left a piece out (changing only a piece that rides along, such as socks by default, does not count), or **From the AI** for outfits Twill suggested to you. **Ready to wear** is also there, to combine with another word. On a computer these sit in a column beside the grid.

The browser's **Back** from an outfit keeps the word, the filters and your place in the grid; **Back to Outfits** in the outfit's **⋯** menu opens the full list. Choosing another word drops what you have ticked.

To delete several outfits, choose **To rate**, **Saved** or **Worn**, or **Replacements** or **From the AI** under **Filter**, then open **…** and choose **Select**. The month of what you wore is in **History**.

On a saved outfit, choose **Wear today** to log it for today. For another day, open **More actions** (**⋯**), choose **Wear on…**, pick the **Wear date** (today or a past day), then select **Log wear**. For an outfit you have not saved yet, **Save to Outfits** under **More actions** saves that outfit under the name you enter, without making a copy. The box starts with the outfit's name, or its occasion and today's date if it has none. **Save to Outfits** is unavailable while the outfit holds a piece you do not own.

**Edit** on a saved outfit opens the same rows. There, **Save** asks only for the name. To keep the outfit and make a similar one, open it and choose **New outfit from this** under **More actions**: Build opens with its pieces, so you can swap one and save. At least one main piece must change; other socks or another belt alone do not make a new outfit. It is unavailable while the outfit holds a piece you do not own. Your unsaved draft in Build stays as it was. On the **Edit** screen, change a counting piece on a worn or rated outfit and choose **Save Changes** to save the new combination separately in **Outfits**; the box says so first when you took such a piece out, and the editor then opens the saved outfit. On any outfit, if the new pieces match an outfit you already have, the save lands on that outfit instead. The original keeps its pieces, wear history, and rating. The new outfit gets your own notes, not text another app wrote for the original. Renaming the outfit or swapping a ride-along piece like socks keeps the same outfit. One case differs: after you buy an item you were considering, saving or renaming an unworn, unrated outfit that holds it goes to the outfit you already have with the same main pieces, if there is one.

### Use the daily view

**Suggest Outfit** shows one day: today, tomorrow or a past day. Use the arrows beside the day; the calendar button goes back to today. To choose an outfit for a later day, see **Plan a day ahead**. Below the suggestions, **Your outfits** starts with saved outfits that are ready to wear, then lists the rest of **Outfits**; search it by name or occasion. **Past outfits** lists every earlier wear with its date, and **I wore this** there logs the pieces that wear had. Both show a few at a time; choose **Show more** for the next ones. Once the day is logged, **Worn** lists every wear of the day in their place.

**Suggest Outfit** refreshes automatically when you edit an outfit or item, change an item photo, log an item wear, or update an item's wash status elsewhere in Twill.

An outfit you planned with **Plan for a day** is listed first, and only once. **Not today** on it also clears that outfit's other cards for that date. When **Undo** brings a planned outfit back, it is the only planned outfit left for that day.

Choose **Not today** to pass on a suggestion for that date. **Never** also keeps that outfit out of future suggestions, even with different socks. Twill tells the AI to avoid combinations you've recently marked **Never** when it generates new options.

Twill suggests unrated outfits and ones rated 4 or 5 stars. For **Get options**, scheduled suggestions, and single-outfit **Suggest**, a 3-star outfit can appear if the date has no eligible open option and no unrated or higher-rated outfit fits. An open option stops counting if you mark it **Never** or rate it 1 or 2 stars. Trip plans can use 3-star outfits when no unrated or higher-rated outfit fits, even if the date already has an eligible open option. Change or clear a low rating to make the outfit eligible again. Unanswered suggestions expire after their date in your time zone. You can still see the suggestion date and rate the outfit. If you later log a wear with different pieces from that suggestion, Twill records the swap.

Choose **I wore this** to log the selected outfit, or **Swap a piece** to replace a garment before logging. The picker loads all clean, ready wardrobe items and lists matching replacements alphabetically after the current piece. Wait for **Loading...** to finish before logging. If loading fails, an error appears and logging stays disabled. You can record today or a past day. Logging the same pieces again returns the existing wear and counts laundry once. To log different pieces on that date, use **Undo** or **Replace** first. **Replace** appears when the day has one wear. **Undo** removes only the wear for that date: other wears of the outfit, and wears you logged from an item, stay. It also keeps the outfit's **Overall Rating**. If you swapped onto another suggestion's pieces, that outfit appears under **Replacements**, and **Undo** brings both cards back for today's or tomorrow's suggestions. If both were planned outfits, only one comes back. Check **Washed since?** when asked about laundry in between.

On a suggestion, **I wore this** logs the wear for the selected day in one step. The logged outfit appears under **Worn**. When you swap a piece that counts toward the outfit, the resulting outfit opens after logging. Swapping a piece that rides along, such as socks by default, updates the wear and keeps the same outfit. To write a note about an outfit, open **More actions** on its page and choose **Add note**. A note added this way joins the outfit's notes, on a new line under the earlier ones. To write or change the note of one wear, choose **Add note** under that wear on the outfit page. Later AI suggestions read your most recent notes on wears and outfits, up to 20, together with your **Not today** and **Never** notes.

Every outfit page has five stars, and every outfit card in the daily view, and **Today**, has **Rate**, whether or not you wore the outfit. On a card, select the stars, add a comment if you like, then choose **Save**. The card then shows the stars, and the comment joins the outfit's notes. **Clear rating** is unavailable while the comment has unsaved changes. On **Outfits**, you rate on the outfit’s page, and a rated outfit leaves **To rate**. Choose **Change rating** to pick a different star, or **Clear rating** to remove it.

An outfit has one rating, shared by all its wears.

The outfit page starts with your photo of the outfit, or the AI preview when there is no photo, with the pieces beside it. Small pieces such as belts and socks share the last row, and a long list scrolls. With neither picture, the page shows the pieces alone. Select a piece to open it. An AI preview is shown in a tall frame, which can hide part of its sides; your own photos are always shown whole. Select the picture, or a photo of the outfit, to see all of it. Close it with **X**, a tap beside it or your phone's back gesture. Below are the name, the day you last wore it, up to three other days, five stars, the notes and the occasion. Tap a star to save the rating. To remove it, choose **Clear rating** under **More actions**, and to write a comment, choose **Add note**.

At the bottom on a phone, or above the name on a computer, **Wear today** is shown on saved outfits. Next to it is **Edit** when there is a picture, or **See it on me** when there is none. **More actions** (**⋯**) holds the rest, such as **Add note**, **Back to Outfits** and **Delete**, and **See it on me** when you have a photo but no AI preview. **Delete** asks first. If you wore the outfit, **Yes, delete** also undoes its wears, and laundry you logged since is kept. **History** at the top opens your history.

The outfit page also shows:

- the outfit's photos, each photo with **Delete photo**
- the pieces, with **Rides along** on pieces such as socks that do not make it a different outfit
- every wear date with the pieces, photos and notes of that day, or **Not worn yet**. **Undo wear** takes that day back and keeps the outfit, and may ask **Washed since?** first, as in **History**; **Undo a wear** under **More actions** brings you to this list
- **Suggested on**, the dates the outfit was suggested and what happened to each
- **Similar outfits**, which differ by one counting piece swapped, added or removed. Outfits holding a piece you do not own are left out. Select one to open it.

A link or bookmark to an outfit that was merged into another opens the remaining outfit.

**History** opens on the month. A day you wore something shows its picture: your own photo, else the outfit's AI picture if you chose it for the card, else its main pieces, without small ones such as socks and accessories (an outfit of only small pieces shows those). A day with several outfits shows the first picture and how many there are. A dot marks a day with a scheduled suggestion, another a day with a suggestion you asked for.

Tap a day to see its outfits (below the calendar on a phone, beside it on a computer), both worn and suggested, with their stars; tap an outfit to open it, and tap the day again to close it. A planned outfit is shown as its pieces. With no day chosen, the space shows the clothes and shoes you wore twice or more that month (swipe the row if there are more than four); socks, underwear and accessories are not counted. Change months with the buttons at the bottom of a phone screen, or the arrows at the top on a computer.

Choose **List** to see logged wears, newest first, and **Month** to return. Each wear shows the garments worn and a photo when available. Choose **Rate**, select the stars, write or change that day's comment if you like, then choose **Save**. Choose **Clear rating** to remove it; it is unavailable while the comment has unsaved changes.

To remove a wear, choose **Undo** on its row. If **Washed since?** appears, leave washed items checked, then choose **Confirm**.

### Log from an outfit selfie

1. Open **Outfit selfie** and tap **Take photo** to use the camera, or **Choose photo** to pick one you already took. A full-length mirror photo works best.
2. Review the wardrobe pieces the AI recognized. Remove an incorrect match, use **Swap** to replace it, or **Add item** to include a missing piece. Both show pictures of your wardrobe to choose from.
3. Choose **Log outfit** only after the selection is right. This saves the photo with the wear. If you already have an outfit with these pieces, the wear is logged on it. **View outfit** opens the logged result and its saved photo.

The selfie matches existing wardrobe items. If nothing matches, add or correct your wardrobe photos first. If you confirm the same pieces already logged today, Twill returns the existing wear and keeps its photo. To confirm different pieces, undo today's wear first.

For just one piece, open it in Wardrobe and choose **Log wear**. Its item dialog shows wear history and total wears. Each wear lists the pieces you actually wore that day, even if the outfit changed later.

### Keep a photo with an outfit

Open a saved outfit from **Outfits**. Under **Photo of me wearing it**, use **Add photo** to attach a photo without matching the garments again. On the outfit cards of the daily view, the selected card picture appears to the right of the outfit’s pieces; with no picture, the pieces use the full width. On a card with seven or more pieces beside a picture, a piece in the wash shows a dot instead of the word **Wash**, and the line under the card still counts the pieces in the wash. The source badge sits beside the outfit details. Use **Show AI preview** to open the preview and its **Redraw**, **Comment**, and **Delete preview** controls. Before a preview is saved, use **AI preview** to open its creation controls. When the preview is the selected picture, opening its controls does not repeat the image. On the outfit page, expand **Photo of me wearing it** to manage the attached photo. Your photo always comes first there, whatever **Show on card** says.

Use **Show on card** to choose the picture shown in **Outfits** and on outfit cards:

- **Automatic** uses your photo when one exists; otherwise it keeps the garment thumbnails.
- **My photo** uses the attached outfit photo.
- **AI preview** uses the saved generated preview.

If the selected picture is unavailable, the card shows garment thumbnails. **Delete photo** removes the attached photo while keeping the outfit and its AI preview. The card then shows the outfit's newest remaining photo, unless you chose to show the AI preview. Deleting the outfit also deletes its attached photo. Deleting an unworn copy keeps a photo its outfit still shows. Deleting an outfit you wore from its own page also undoes its wears. When you delete several outfits at once, the unworn ones are deleted and the worn ones stay. Deleting an outfit also removes the dates it was suggested. Family outfit cards show garment thumbnails; they do not show your attached photo or AI preview.

Sources: [outfit builder](../frontend/app/dashboard/outfits/new/page.tsx), [outfits page](../frontend/components/look/outfits/outfits-screen.tsx), [outfit detail](../frontend/app/dashboard/outfits/[id]/page.tsx), [daily view](../frontend/components/day-outfits.tsx), [wear corrections](../frontend/components/undo-wear-actions.tsx), [history](../frontend/app/dashboard/history/page.tsx), [selfie page](../frontend/app/dashboard/selfie/page.tsx), [outfit photo controls](../frontend/components/outfit-photo.tsx), [outfit photo storage](../backend/app/services/outfit_photo_service.py), [feedback dialog](../frontend/components/feedback-dialog.tsx), [History rating action](../frontend/components/outfit-history-card.tsx), [card rating](../frontend/components/outfits/outfit-card-rating.tsx).

## Keep laundry up to date

Each item tracks wears since its last wash. With **Count wears**, an item needs washing when it reaches its wash interval and is excluded from normal outfit recommendations.

In **Count wears** mode, an item with a **Quantity** above 1 counts wears one copy at a time. When the copy you are wearing reaches the wash interval, that copy goes in the wash, the clean count drops by one (**2 of 3 clean** becomes **1 of 3 clean**), and the next copy starts at zero wears. The item stays in suggestions while at least one copy is clean. **Needs wash** applies only when no copy is clean, or after **Put in the wash**, which holds until **Mark Washed** even if you add a copy. With a wash interval of **Never**, copies never go in the wash from wear.

In **Settings > Washing**, choose a mode for each clothing type you own. Mode and wear interval changes save automatically for your wardrobe.

The **Outfit** switches save which clothing types should distinguish one outfit from another. By default, socks, neckwear, accessories and underwear ride along. The other clothing types count. Tops, bottoms, suits, dresses and other one-piece clothing, and footwear always count and cannot be switched off. They say **Always** in place of a switch. To change other types, flip their switches, then choose **Review changes**. The preview shows each outfit that is **Combined** or **Split off**, which ones **Will be marked Never**, and what switching back can't restore. **Apply** saves the switches and lists what changed. **Cancel**, or a refused or busy save, leaves the switches as they were. If the server doesn't answer clearly, the page says it couldn't tell and shows the switches as saved on the server. A change that regroups nothing saves without a preview. **Reset preferences** keeps these switches.

- **Count wears** is the default. Choose 1 to 30 wears before washing, or **Never**. **Reset** appears under a type you changed and restores the built-in interval. If you switch back to this mode, the interval applies on the next wear or undo.
- **I'll mark it** keeps counting wears. Logging a wear preserves the item's wash status and clean-copy count. **Edit item** disables the wash interval for these types. Trip planning can use clean pieces past their wear interval, with the usual single-wear limits for items like shirts and dresses. Use **Put in the wash** when the item needs washing. After you log an outfit in Twill, each clean piece of these types is listed with **Fresh** and **Needs wash**. **Needs wash** works the same as **Put in the wash**. Leave it on **Fresh** and nothing changes. Pieces with a copy already in the wash, or worn or washed since that day, are not listed, and neither is anything from a wear logged through an integration. Undoing the wear removes the question, but a piece you marked stays in the wash until **Mark Washed**.

1. For a type set to **Count wears**, open an item and edit **Wash Interval** to override its type interval. To clear an override and use the type interval, leave the field blank and save. The **Default** placeholder shows the type interval.
2. Use **Put in the wash** if it needs washing earlier. This puts every copy of the item in the wash. It is offered only while no copy is in the wash.
3. After washing, open **Closet**, then **Filter** on a phone or the column on a computer, open **More**, choose **Needs wash**, open the clean items, and select **Mark Washed**. This resets their wash status so they can return to suggestions and makes every copy clean again.
4. An item with only some copies in the wash from wear is not listed under **Needs wash**. Find it by its clean count on the wardrobe card (such as **1 of 3 clean**), open it, and select **Mark Washed**. The button shows **Mark Washed** whenever any copy is in the wash.

When you undo a wear and leave an item unchecked under **Washed since?**, the app removes its later wash records and rebuilds its wash status using the current laundry mode. This restores any **Put in the wash** mark those washes cleared. In **I'll mark it** mode, an item stays clean if the removed washes cleared only dirt from counted wears. After you switch back to **Count wears**, undo counts the remaining wears using the current wash interval.

Use the item's wash and wear history to check a surprising status. Logging what you actually wore keeps this count useful.

Sources: [item dialog](../frontend/components/item-detail-dialog.tsx), [Fresh or Needs wash](../frontend/components/look/fresh-or-wash.tsx), [item updates and wash records](../backend/app/services/item_service.py), [recommendation eligibility](../backend/app/services/recommendation_service.py), [wardrobe labels](../frontend/messages/en/wardrobe.json).

## Plan a trip

1. Open **Trips**. Enter **Destination**, **Departure**, and **Return**. Departure must be today or later.
2. Select **Occasions** for the trip. The selected occasions repeat in order across the days. The form allows up to 14 days.
3. Choose **Plan trip**. Each day shows its outfit's pieces, or **No outfit**. Select a day to inspect its outfit.
4. Review the **Packing list**, which shows how many days each item is worn, and how many to pack when it is more than one. Open a piece to inspect it in Wardrobe. On a computer, the form stays beside your trips.

Each day has its own outfit suggestion and weather, in the temperature unit from **Settings > Suggestions**. Suggestions that use the same outfit share its wear history, rating and saved status. Check whether the weather comes from a forecast or a climate average when planning far ahead. Overlapping trips are rejected.

Deleting a trip removes its suggestions. An outfit stays if another trip or suggestion uses it, or if you wore, rated, saved, named or added notes or a photo to it, or marked it **Never**. Other outfits made for the trip are deleted.

Trips leave out pieces marked **Indoor only**. Trip planning needs available clothes, working AI planning, and destination weather. If it fails, check the dates and wardrobe, then ask the operator if AI or weather is unavailable.

Sources: [trip planning service](../backend/app/services/trip_service.py), [trips page](../frontend/app/dashboard/trips/page.tsx), [one trip](../frontend/components/look/trips/trip-section.tsx), [trip labels](../frontend/messages/en/trips.json).

## Schedule outfits and notifications

### Set a schedule

1. Open **Settings > Notifications** and choose **Add Schedule** below **Delivery Schedule**.
2. Pick **Day**, **Time**, and **Occasion**. Check your **Timezone** in **Settings > Account** first.
3. **Send notification** defaults to on. If it is on and no enabled channel is available, the worker skips outfit generation entirely. Set up and enable a channel, or switch **Send notification** off to generate outfits without sending notifications.
4. Enable **Notify day before** to deliver on the previous day at the configured **Time**, using tomorrow's forecast when available. Choose an evening time if you prefer. Review the displayed notification day and time.

Review generated outfits in the daily view. Schedules can be enabled, disabled, or deleted independently of channels.

### Add a delivery channel

Under **Notification Channels** in **Settings > Notifications**, choose **Add Channel** and a channel type:

- **ntfy Push Notifications**: use the server URL and topic agreed with the operator, and subscribe to that topic in your ntfy app. Add an access token if the server requires one; a server-configured token may be used when offered.
- **Mattermost**: supply an incoming webhook created in Mattermost.
- **Email**: enter the delivery address. The operator must configure SMTP before the app can send email.

Use **Test** to check delivery when you are ready to receive a notification. A saved channel alone does not prove delivery works. You can enable, disable, or delete channels. A channel marked **Invalid settings** must be deleted and added again.

**View Outfit** in an outfit notification opens the suggested outfit. Integrations can use `POST /api/v1/outfits/{id}/undo-wear` and `POST /api/v1/outfits/{id}/feedback` with a `wear_id` or `date`. When an outfit has several wears, undo without one of them returns the wear dates to choose from, and so do comfort, style and change notes. A comment without one joins the outfit's notes. Integrations can also undo the wear logged from a notification's suggestion with `POST /api/v1/notifications/{id}/undo-wear`. After swapping to another suggested outfit, undo from either suggestion's notification reopens both suggestions. If they are for today or tomorrow, they return to **Your day**.

The operator must provide a reachable ntfy server for ntfy delivery. Email delivery, including family invitation emails, requires the server's `SMTP_*` configuration. Scheduled generation also depends on the server's background jobs running.

Sources: [notifications page](../frontend/app/dashboard/notifications/page.tsx), [notification labels](../frontend/messages/en/notifications.json), [channel form](../frontend/components/notifications/add-channel-dialog.tsx), [delivery providers](../backend/app/services/notification_providers.py), [server configuration](../backend/app/config.py), [worker jobs](../backend/app/workers).

## See clothes on yourself

### Add reference photos

Open **Settings > Preview photo** and choose **Show photos**. Start with **Front**, which is required for previews. You can also add **Quarter turn** and **Side**, for up to three full-length views in even light. Face the camera for the front view.

**In clothes** is an optional extra photo: you in an outfit, with your whole body in the picture. Have someone else or a timer take it, not a mirror, with the phone at belly height. With this photo, Twill changes the clothes and the background of your real picture, then your stance, so your build stays yours. The angles then no longer go into the drawing, except your face from **Front**. **Front** is still required. Adding, replacing or removing **In clothes** marks saved pictures out of date; nothing is redrawn until you choose **Redraw**.

For the three angles, wear fitted clothes that show your shape clearly. A swimsuit or underwear is also an option if you are comfortable using those photos. Loose clothes hide your proportions and give the image generator less information. The generator uses the build and proportions visible in your photos, plus your height, inseam, and usual shirt, pants, and shoe sizes.

Replacing or removing the front photo deletes saved outfit previews and keeps your other photos. Replacing it happens as soon as you choose a file, with no confirmation. Removal asks for confirmation before proceeding. Use photos you are comfortable sending to the image-generation provider configured by the operator.

### Generate and improve a preview

Open an outfit and select **See it on me**. Preview generation requires reference photos and an image model with an API key configured by the operator. The preview uses your reference photos for your build, along with your height, inseam, and shirt, pants, and shoe sizes. Other measurements help with fit checks and suggestions. Use **Redraw** to adjust the build to better match your photos. With an **In clothes** photo, a request for a wider build is not followed. A generated picture is an illustration of a look; it cannot establish how an actual garment will fit.

Pictures are drawn tall, two wide to three high, with your eyes on the camera and a calm, friendly expression unless your preferences or redraw note ask otherwise.

Under **Settings > Preview photo**, **Pose** sets how you stand: **Casual**, **Hands in pockets**, **Arms relaxed**, **Walking**, **Power stance** or **Adjusting a cuff** (the collar when there is no cuff). **Surprise me**, the default, picks one at random and never the pose of the outfit's current picture. Choose **Save preview preferences** to keep your choice. It applies to the next drawing and does not mark saved pictures out of date. To change one picture only, choose a **Pose** in the **Redraw** dialog; the saved setting stays unchanged.

You can also type a pose under **What should change?**, such as “put me in a superhero pose” or “arms crossed, looking away.” It wins over the **Pose** choice, for that picture only. Your clothes, face and build stay the same. A prop or costume appears only if you ask for it.

With an **In clothes** photo, every drawing takes two image-generation calls: the clothes, then the stance. Without one, layered outfits are drawn in stages: the base outfit first, then up to two outer layers from the inside out. Each layer edit requires another image-generation call. A drawing takes about a minute, and **Drawing your picture** shows in the picture's place meanwhile. You can leave the page: the drawing goes on, and it shows again when you come back. If the connection times out, the preview keeps checking for the finished image.

When configured, layered outfits drawn without an **In clothes** photo use a try-on step for fit before the image model refines each garment's details.

When the outfit has a real photo and an AI preview, select **Compare with my photo** and confirm the paid call. The visible differences fill **What should change?**. Edit the note, then select **Redraw**. Comparison never runs automatically. The photo-informed flag belongs to each feedback entry; a later comment on the same AI call does not carry it.

Use **Comment** and the **Comments** field to say what worked and what did not, then press **Save**. The comment appears below the preview controls. Clear the field and save to remove it. Use **Redraw** and **What should change?** to request a correction, such as a longer hem or a different shade. If the interface says **Preview is out of date**, your clothes, photos, measurements, or preferences have changed since it was made. Generate a current preview before judging the result.

Under **Preview preferences**, save up to 10 lines of 120 characters each, such as “show the whole shoe.” Set **Shirts** separately to **Tucked**, **Untucked**, or **Let each outfit decide**, then choose **Save preview preferences**. Twill asks the image model to follow your lines for expression, framing and how clothes are worn, such as “look away from the camera.” They cannot change your clothes, sizes, the **Shirts** choice or the **Pose**. Your note on **Redraw** wins over your lines and the **Pose**. Select **Redraw** to apply them to a picture you already have.

Twill also updates these preferences from your notes. After you save a **Comment**, or a **Redraw** with a note finishes, it looks for wishes that apply to every picture, such as “look more cheerful,” and adds, rewords or drops lines. What you liked becomes a line to keep. Notes about one outfit, such as “this jacket’s sleeves are short,” leave the list alone. Notes about pose add no lines; use **Pose** for that. A note about tucking every shirt changes **Shirts**. Lines a note does not touch stay as you wrote them.

A line you delete stays gone unless you type it again or a later note asks for it. A note you sent before your last edit, or before a newer note that changed the list, can only add lines. It cannot bring back a dropped line or old wording. A reset discards it. If a note could not be used, Twill tries again about every 15 minutes, up to three times in all. A changed list marks older pictures out of date. When the operator turns off the built-in text AI, notes do not change the list.

The list shows **1 line added from your note**, or **Updated from your note** when the last note only reworded or dropped lines. If the last note could not be used, it shows **Could not learn from your last note**. If a note changed the list while you were editing it, choosing **Save preview preferences** adds its changes to your draft and shows **List changed. Check it and save again.** If the note reworded a line you had deleted, the new wording appears; delete it again to drop it. Past the limit, **Use up to 10 lines, 120 characters each** appears instead and nothing is saved.

Sources: [photo and preference settings](../frontend/components/preview-photo-settings.tsx), [outfit preview](../frontend/components/outfit-preview.tsx), [preview service](../backend/app/services/preview_service.py), [learning from notes](../backend/app/services/preview_learning_service.py), [drawing from a photo in clothes](../backend/app/services/preview_dressed.py), [image instructions](../backend/app/prompts/outfit_preview.txt).

## Try before buying

**Wishlist** shows each piece's picture, brand, name, price, planned size and the first line of its note: two across on a phone, four on a computer. A long name stops after two lines; the piece's own page shows all of it. On a phone, open it from **More**; **Closet** on its title line leads back. The **…** button on a piece opens its actions; press it again to close. Press a piece's picture or name to open its own page.

1. Open **Wishlist**, then **Add a piece** (on a phone, in the **…** menu on the title line).
2. Paste a **Product link** and choose **Read link**, or drop in a product screenshot. Link reading works with public pages, not signed-in store sessions. If a store blocks reading, try an image. The image form accepts JPEG, PNG, or WebP up to 20 MB.
3. On **Confirm product**, review the name, brand, price, currency, selected size and color, fabric, care, and fit notes. Select the product images you want to keep, then save. Check the extracted details and fill in anything missing.
4. Once the item is ready, open the piece's **…** button. **Preview on me** lets you preview it alone or with selected owned pieces. **What would I wear it with?** asks for outfits using your wardrobe. If an outfit with the same main pieces already exists, you get that one back unchanged, so you may see fewer than three ideas. The item you are considering always counts as a main piece, even socks or a belt. A new preview outfit is not saved under **Saved**, even after you buy the item. To keep it then, open it and choose **Save to Outfits**. If you already have an outfit with the same main pieces, that one is saved.
5. If you purchase it, **Bought it** moves the item into your wardrobe after confirmation. A piece on the wishlist always sets an outfit apart. Once bought, your **Outfit** switches in **Settings > Washing** apply, so outfits that now have the same pieces become one, with every wear, note and photo, the newest rating and the bought piece. A drawing that does not show the bought piece is removed. The page says how many outfits were combined. If it says it is busy, nothing was bought: try again. **Passed** on the piece asks for a reason and moves it off the wishlist. To see passed pieces, choose **Passed** on the title line (on a phone, in its **…** menu); to return, choose **Passed** again (on a phone, press **Passed** under the title, or choose **Wishlist** in the **…** menu). **Move back**, under a passed piece's **…** button, restores it to **Wishlist**.

A piece's page has its own address and shows the picture, brand, name, price, **Planned size** and **Your note** (**Full note** shows all of a long one). On a computer, the pictures at the top switch between pieces on your wishlist.

- **Edit note and link** changes the note and the **Shop link**. Only http and https links are accepted. Only what you changed is saved. An unsaved change stays on that piece in this browser tab until you press **Save** or **Cancel**, and if a save fails after you have left the page, a message says so. A bought piece cannot be edited here, so **Bought it** saves an unsaved change first. If that save fails, or the unsaved link is not an http or https link, nothing is bought. **Edit note and link** is off while a change to the piece is being saved.
- **Open** followed by the shop's name opens the link in a new tab. The shop is not told which page you came from, and Twill reads nothing from it until you follow the link.
- **Should I buy this?** runs only when you press **Check**, and lists what speaks **For** and **Against**. The answer is not saved.
- **Fit evidence** shows the size from your fit profile, skip-list matches, fabric notes and pieces you own that are alike.
- A line starting **Your**, with the name of one of your pieces and how many times it was **worn**, appears when that piece is close to this one in brand, type and other details. Under it are up to three of your photos from days you wore that piece, looked for in your newest 40 wears. A day without a photo is not shown.
- **Passed**, **Bought it**, **Move back**, **What would I wear it with?** and **Preview on me** work as on the list. The page then says whether the piece was bought or passed.

Outfit ideas from **What would I wear it with?** stay when you close the window, until you leave the page or ask again.

Under a piece's **…** button, **Edit** corrects the name, price, currency, or planned size. **View source** returns to the product page when a source link is available.

The optional Send to Twill browser extension can capture a product from its store page. Ask the operator for an installation built from this fork and follow the [extension setup instructions](../extension/INSTALL.md); it needs an access token and sign-in in the same browser.

If a save partly succeeds, use **Retry details** to finish it. If the save status is unknown, check your wishlist before continuing, so you do not create a duplicate.

Sources: [Wishlist page](../frontend/app/dashboard/considering/page.tsx), [piece page](../frontend/app/dashboard/considering/[id]/page.tsx), [link and image entry](../frontend/components/considering-fallback.tsx), [product confirmation](../frontend/components/considering-import.tsx), [preview action](../frontend/components/considering-preview-action.tsx), [suggestions action](../frontend/components/considering-suggestions-action.tsx).

### Read fit evidence through the API

Signed-in integrations can request `GET /api/v1/considering/{id}/fit-evidence` for a ready, active item on their own wishlist. The response includes brand-size and skip-list matches, fabric comparisons with owned pieces, explicit ratings and feel notes, possible duplicates, and sampled outfit ideas.

Keep **Fit profile** current and record item notes with `Rating:`, `Size:`, `Fabric:`, `Fabric detail:`, `Fit:`, `Warmth:`, `Line:`, `Color:`, `Works:`, `Doesnt:`, or `Style:`. Ratings accept `love`, `like`, `mixed`, and `dislike`. Missing information stays unknown; a shared fiber alone does not establish comfort or fit. Outfit ideas ignore weather and laundry, and do not test every possible combination.

Each fact cites its item or fit-profile row. Conflicting sizes yield no recommendation. The endpoint makes no AI calls and saves no outfits or wear history. Items return 404 if they are unready, missing, archived, bought, passed, or owned by another user.

Fabric notes without percentages appear as quoted note text in `feel.fiber_notes`. Conflicts read as "can't tell" and leave the composition unresolved.

Fiber comparisons require complete explicit compositions; stored material is context only. Outfit results separate `pool_truncated` from `idea_limit_truncated`.

Feel excerpts match only when their sets are identical and nonempty; other prose comparisons stay unresolved. Feel status excludes brand, line, type, and subtype comparisons.

Source: [fit evidence](../backend/app/services/fit_evidence_service.py).

### Request a buying check through the API

On **Wishlist**, open a piece's **…** button and press **Check** under **Should I buy this?**. The check runs only when you press the button. It shows the model's estimated chance you will like the item, followed by **Pluses**, **Minuses**, **Unknowns**, and **Outfits it completes**. Each reason names its dimension and links to the cited owned item or **Fit profile**, with your quoted note. The item under consideration appears by name without a wardrobe link. **Outfits it completes** shows the number of ideas, then the first three. Each line lists only the owned items, joined with +, and links to each one. **Show all** opens the full list and **Show fewer** closes it. A notice identifies sampled results when the full list is visible.

A skip-list match, wrong size, or exact duplicate shows a reason instead of a percentage. A near-duplicate warning appears above the estimate. **Not enough to go on yet.** means there is too little evidence for an estimate. **Check is not set up.** means the service is disabled or lacks its key. If you see **Try again later.**, press **Check** again later. Editing the item or planned size clears the result; press **Check** for a new estimate.

Signed-in integrations can also request `POST /api/v1/considering/{id}/buy-check`. The response gives the decision model's estimated percentage, cited pluses and minuses, unknowns, sampled outfits, the model used, and any fallback reason. Skip-list matches, known-wrong sizes, and exact duplicates replace the percentage with a reason. Too few close rated items or conflicting experience produces no estimate. Price is excluded from the request.

The operator configures `WARDROWBE_OPENROUTER_API_KEY`, `BUY_CHECK_PRIMARY_MODEL` (default `baseten/elephant-1:free`), and `BUY_CHECK_FALLBACK_MODEL` (default `typesafe/jev-1.14`). Unavailable or invalid primary answers trigger the fallback. Each attempt is recorded in AI calls. Fallback notices use your enabled ntfy channel, at most once per day; failed notices can retry on the next check.

The response names the requested model separately from the returned model ID, which is limited to 120 characters. Disabling internal AI or text AI returns `error: disabled` without a percentage or provider request.

Feel and quality reasons use Fabric detail and Warmth notes. Pluses cite liked or loved garments; minuses cite mixed or disliked garments, or a Doesnt note for fit. Only notes with text support these reasons. A model direction without supporting experience stays unknown. A low-outfit-count minus cites the count as structured evidence.

## Make suggestions more useful

### Preferences and fit information

On **Colors**, **Fit**, **Washing**, **Suggestions** and **Account**, choices and color picks save immediately, sliders save when released, and text and number fields save when you leave the field. Beside the title, **Saved** confirms a save. If a save fails, **Could not save** appears. The field returns to its last saved value unless you edited it again; the error message gives the reason. Leaving a page saves valid text drafts. Invalid standing rules trigger a warning on navigation links. Invalid rules, coordinates and measurements are still there when you return, with the reason. Saves continue in the same queue when you go to another page. Reloading or closing the tab warns while edits remain; confirming can discard unsaved edits. Preview preferences and the fit profile have their own save buttons. **Saved** disappears while the fit profile has unsaved edits.

**Reset preferences**, on **Settings > Account**, asks first. It restores the defaults for your color picks, **Washing**, **Suggestions**, preview preferences and **AI Endpoints**, and clears your excluded items and combinations. If it fails, **Could not save** stays on **Account** when you return. Your color season, the **Outfit** switches, the preview **Pose**, location, measurements, fit profile, photos and look stay.

**Settings > Account** has your name, email and:

- **Location**: use **Use My Location** or enter both latitude and longitude and review the timezone. Coordinates save together. Browser permission can be denied; manual entry remains available.

**Settings > Colors** has **Favorite Colors**, **Colors to Avoid** and your [color season](#choose-a-color-season).

Each color you avoid is listed under the chart with where it counts. Tap it to switch:

- **Near the face**: only pieces worn near your face, such as tops, layers, coats, hats and scarves. Black jeans and shoes are still fine, and so is a black tee you marked as a favorite or noted as `Rating: love` or `Rating: like`. New colors start here.
- **Everywhere**: every piece, including ones you like. Colors you chose before this setting existed stay here until you change them.

**Should I buy this?** uses the same setting, but a favorite mark does not excuse a new purchase. Under **Against** it names **A color you avoid**.

**Settings > Suggestions** has:

- **Style Profile**: describe the styles you want.
- **Temperature & Comfort**: choose temperature units, sensitivity, layering, and your hot and cold thresholds.
- **Active hours**: choose **Start** and **End** in local time. The end must be at least two hours after the start. Changes save automatically. Outfit suggestions use the hourly weather within these hours (including the end hour) for scheduled outfits, a chosen date, and inspiration. Today uses only the remaining hours; the weather card shows the current reading. Trips use your hours when set; otherwise, they default to 10 AM to 6 PM. If the hourly forecast is unavailable, future dates use the whole-day forecast. **Reset preferences** restores the server defaults.
- **Recommendation Settings**: choose a default occasion, outfit options per day, variety, repeat avoidance, and whether to prefer underused items. Turn on **Suggest underwear** to let daily outfit suggestions include one underwear piece, or two when a **Wear with** rule joins them, such as a bra and panties; it is off by default. See [what suggestions do with rules](#suggest-an-outfit).
- **Standing rules**: add one instruction per line, up to 20 rules of 300 characters each.

**Settings > Washing** sets the laundry mode, wear interval and **Outfit** switch by clothing type. See [laundry](#keep-laundry-up-to-date).

**Settings > Fit** has your body measurements and the fit profile. Under **Body Measurements**, choose metric or imperial units, enter the measurements you know and usual clothing sizes. Unit changes wait for pending saves.

Under **Fit profile**, use **Add brand size** under **Brand sizes** to record a brand, optional line, actual size, and note. Use **Add skip entry** under **Skip list** for brands or lines that do not work for you, with a reason. Each entry is one row with its brand, line and size or reason. Select the row to open its fields. Add neck, sleeve, and thigh measurements in centimeters if useful. Describe a well-fitting piece under **Reference garment**, then save.

Also correct individual clothing details and notes in Wardrobe. Personal measurements, brand sizes, and garment notes serve different purposes; a usual shirt size does not describe every brand's fit.

If Fit profile reports **Profile changed**, another save has changed the stored profile. **Discard draft and reload** replaces your draft with the current version, so preserve any changes you need before choosing it.

**AI Endpoints**, on **Settings > Account**, is an advanced section for custom image-analysis endpoints. Without custom endpoints, the app uses server defaults. Ask the operator for a supported endpoint before changing it; **Test Connection** checks the selected endpoint.

**Access tokens**, on **Settings > Account**, supports integrations that need account access. Create a named token only for an integration you intend to use, copy it when shown, and keep it private. It is shown only once. **Revoke** removes its access when you no longer need it.

### Choose a color season

Open **Settings > Colors** and find **Color season**. Use **Find your season on ColorWise.** to take the ColorWise analysis, then return, select the matching choice, such as **Cool Winter**. The choice saves immediately. Each person sets their own season.

Suggestions gently favor your season's colors for pieces worn near your face, such as tops, layers, coats, dresses, hats, and scarves. Bottoms and shoes are unaffected. For **Soft Summer** and **Soft Autumn**, suggestions also keep an outfit's colors close in depth and do not put black next to stark white. Your explicit favorite and avoid colors take priority over the season; learned color preferences still contribute when scoring applies.

Selecting a season opens a preview of its favorite and avoid colors. Choose **Use these colors** to replace and save both lists immediately (new colors to avoid start as **Near the face**), or **Not now** to keep your current picks.

Choose **Not set** to stop applying a color season.

Changing style sliders keeps your saved color season. Only changing **Color season** updates that preference.

The latest change saves after the current save finishes.

Sources: [color settings](../frontend/components/settings/color-settings.tsx), [season palettes](../backend/app/data/color_seasons.py), [item scoring](../backend/app/services/item_scorer.py), [suggestion preferences](../backend/app/services/recommendation_service.py).

### AI call records

AI results and feedback are recorded to improve the app. These records keep prompt and image sizes and hashes, structured answers, and provider usage when available. Plain-text answers are kept only as sizes and hashes. Preview comments and redraw notes refer to the image you judged; outfit ratings and comments follow the source AI call. Older results and dropped recordings can have no linked call. Call records are deleted with your account.

Signed-in integrations can read their own records with `GET /api/v1/ai-calls` and `GET /api/v1/ai-calls/{id}`. The list accepts `limit` (1 to 100) and returns `next_cursor` for the next page. Pass it back as `cursor`. Family membership does not grant access to another person's call records or private feedback.

Operators can export all users' call records and linked feedback on the server:

```sh
docker compose exec backend python -m app.cli.export_ai_calls --output /data/wardrobe/ai-calls.jsonl
```

Choose a new path in an existing directory. The command creates a mode-0600 JSON Lines file, reports an explicit row count, and fails without overwriting an existing file. Each line has `schema_version: 1`. Export includes family ratings with their author's ID; owner API responses exclude feedback authored by other people.

**Bought it** and **Passed** feedback links to the latest successful `considering_preview` call (or an older `pairing` call) and, independently, the latest successful `buy_check` call for the owned item. Each call must precede the decision's last update. Failed attempts, tagging, redraws, older calls and calls made at or after the decision receive none. Both the owner API and the export include these links.

Saving or wearing a copy of a suggested outfit adds feedback to the original call, so one call can carry several outfit feedback rows.

Operator note: graceful shutdown allows five seconds for writes and one for cleanup; an abrupt stop can lose pending records.

### Review AI Learning

Open **AI Learning** after logging wears, rating outfits, or choosing **Not today** or **Never**. A wear counts in favor, **Not today** counts slightly against, and **Never** counts as a rejection. **Not today** stops counting once you wear that outfit or mark it **Never**. Suggestions you ignore or replace by wearing something else change nothing. The acceptance rate is the share of wears among your wears, **Not today** answers and **Never** marks. Twill tells the AI to keep two pieces apart only after two different outfits you marked **Never** contain both and you have never worn them together. The **Great match!** and **Help us learn your style** insights need at least five of those answers. The dismissal note does not change these figures. A rating counts once toward the average rating. It shows feedback totals, acceptance rate, style ratings, learned color and style preferences, occasion patterns, weather preferences with the average number of pieces, and combinations you tend to like. Red bars mark colors and styles you dislike.

Outfit suggestions use what this page shows, including your active style insights and the weather pattern that fits the day's temperature. Your own choices win: the AI is not told that you favor a learned color if it is on your avoid list or if your color season avoids it, unless you chose that color as a favorite. **Should I buy this?** follows the same color rule. It also uses your colors to avoid, your color season and your active style insights.

If there is no learning data yet, rate an outfit, log a wear, or choose **Not today** or **Never** first, then use **Compute Now** to process it. **Recompute** refreshes an existing profile. When existing insights are shown, **New Insights** requests fresh style insights; **Dismiss** hides an insight. Review **Suggested Preference Updates**, then choose **Update Preferences** to open **Settings > Colors** and make the changes you want.

These summaries reflect recorded feedback. A blank section can mean there is not enough feedback yet.

Sources: [settings pages](../frontend/app/dashboard/settings), [shared saving](../frontend/lib/hooks/use-preference-fields.ts), [fit profile page](../frontend/app/dashboard/fit-profile/page.tsx), [fit profile form](../frontend/components/fit-profile-settings.tsx), [access tokens](../frontend/components/access-token-settings.tsx), [learning page](../frontend/app/dashboard/learning/page.tsx), [English settings](../frontend/messages/en/settings.json).

## Share with a family

**Family** and **Family Feed** are not available for now: no menu shows them, and an invite link opens **Today**. Nothing stored is removed. What follows describes them for when they return.

Family membership is optional. It enables shared outfit browsing and ratings; consider that sharing before joining.

1. Open **Family** and choose **Create Family**, or use **Join Family** with an **Invite Code** supplied by an existing family.
2. A family admin can share the code or use **Send Invite** for an email invitation. If the invitation is saved but email cannot be sent, share the code instead.
3. Admins can edit the family name, regenerate the invite code, manage member roles, remove members, and cancel pending invitations. Review confirmations before removing someone.
4. Use **Open Family Feed** to browse what other members wore. The feed lists one card per logged wear, newest day first, so an outfit worn twice appears twice. Each card shows the occasion that wear was logged for: the suggestion's occasion when the member wore a suggestion, or the occasion they chose when they logged it in Studio. A swapped wear keeps the occasion of the suggestion it started from, and Studio and saved-outfit wears use their own occasion. Open the rating form with the member's Rate button, or **Edit** for an existing rating. Choose a rating and optional comment, then **Submit Rating** or **Update Rating**. Your rating applies to the outfit, so it shows on every wear of that outfit, and each person's newest rating replaces their earlier one. To remove your rating, select the trash icon (**Remove rating**) beside it; it disappears from every wear of that outfit, and other members' ratings stay.
   Integrations can list a member's logged wears, one entry per logged wear, with `GET /api/v1/families/members/{id}/wears`, rate a worn outfit with `PUT /api/v1/families/outfits/{id}/rating`, and remove your own rating with `DELETE /api/v1/families/outfits/{id}/rating`. Each person keeps one rating per outfit, shown on every wear.
5. Before choosing **Leave Family**, a sole admin with other members must make another member an admin or remove all other members. Then confirm leaving. Removing all other members and then leaving deletes the family; its old invite code cannot restore it. You can rejoin later with a valid invite code only if the family still exists.

Sources: [family leave and feed endpoints](../backend/app/api/families.py), [family feed service](../backend/app/services/family_service.py), [family management](../frontend/app/dashboard/family/page.tsx), [family feed](../frontend/app/dashboard/family/feed/page.tsx), [family labels](../frontend/messages/en/family.json).

## Read your wardrobe statistics

**Analytics** shows item totals, outfits generated, acceptance rate, and total wears. Each outfit counts once toward the outfit total and average rating, even if you've worn it several times. **Total Wears** counts each logged outfit wear. **Acceptance Rate Trend** shows how many suggestions each week had, then the share you wore out of those you wore or dismissed. Color and clothing-type charts describe your wardrobe's mix. **Most Worn**, **Least Worn**, and **Never Worn** help you find favorites and overlooked pieces. Select a piece to open it. Under **Insights**, the line about items you've never worn opens **Clear out**.

Wear statistics depend on logging wears, and acceptance statistics depend on responding to suggestions. Empty charts are expected before you have that activity. Use the figures to see which items get regular use.

Source: [analytics page](../frontend/app/dashboard/analytics/page.tsx).

## When something does not work

- Missing weather: review your location and timezone in **Settings > Account**.
- Incomplete item details: check the analysis queue, then edit the item or retry analysis.
- No useful outfit: add missing basics and footwear, correct tags, check laundry status, and review the occasion and preferences.
- Missing notifications: check the channel, schedule, delivery switch, and timezone. Ask the operator to check SMTP, ntfy, or background jobs as appropriate.
- Unavailable AI or image generation: ask the operator to check the server's AI service and image-model configuration. Text, vision analysis, and image generation have separate requirements.
- Failed product link: try a screenshot instead.

When reporting a problem, include the page, what you selected, the visible error, and roughly when it happened. Avoid sharing access tokens or private photos in a public issue.

Operator setup: [AI configuration and notifications](../README.md#configuration), [server settings](../backend/app/config.py).

## Photo access

Sign in to view photos. A copied photo link works only for someone with access to that photo. Family members can view item photos. Reference photos, AI previews, outfit selfies, and inspiration photos are visible only to their owner.

Sources: [item photo access](../backend/app/api/images.py), [preview and selfie access](../backend/app/api/users.py), [inspiration photo access](../backend/app/api/inspiration.py), [browser photo route](../frontend/app/photos/[...path]/route.ts).

## Session replay and error reporting

The replay recorder loads with the app's analytics code instead of a separate recorder script.

On allowed hosts, replay embeds photos as WebP images so the player can display them without signing in to the photo server.

Your server operator can enable PostHog for session replay and client error reporting. On a host the operator allows, replay records what you type and shows images. Session replay always excludes access tokens, notification tokens and topics, Mattermost webhook URLs, and family invite codes. On any other host, replay masks what you type, blocks images, and masks the body measurements and fit profile sections. Users are identified by their Twill ID. Signing out resets that identity. Accounts listed by the server operator are never recorded. Replay starts only on a fresh page load and stops for the rest of that page when the session refreshes, the account changes, or you sign out.
