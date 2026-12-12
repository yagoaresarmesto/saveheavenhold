# Local profile summary and decoration

The guild member panel's `/user/get-user-summary` read serves the saved local
player. It returns the player's Arena trophy and rank, the local guild view,
and six personal scarecrow scores when the player is in a guild.

In **Guild Member Status**, selecting **Local master → Profile** requests
`/user/get-user-profile-card`. Android 3.58.0 previously received a rejection
because this offline placeholder has a different user ID. Both the card and
summary now accept that ID only while the current guild roster lists the
placeholder. They use a temporary guest with the roster's Knight avatar,
empty equipment, no stickers and zero scores. No second account is saved.
Protocol tests cover both reads with SQLite writes disabled, including a
player whose ID would otherwise collide with the placeholder. Rendering the
temporary card in the Android client still needs confirmation.

| Request | Local behavior |
|---|---|
| `/user/open-profile-sticker-pack` | Returns the earned sticker packs saved for this account, including packs acquired through the supported Kama-ZONE shop. |
| `/user/set-profile-board` | Saves a board listed under one of the account's earned packs. |
| `/user/set-profile-stickers` | Saves the stickers' catalog IDs, placement, rotation, text and layering. The installed Global catalog allows up to 20 stickers and one text sticker. |

Reopening the player's card loads the saved design. Other player IDs remain
unavailable. The imported save has no recorded sticker packs. Automated
editing tests used an eligible fixture with owned packs,
verified that the design survives a reconnect, and checked that a retry of an
old request preserves the newer design.
