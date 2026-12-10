# Local administration

To add gems, close the game, open the standalone dashboard, and stop the game
backend from **Services**. In **Inventory → Account**, choose the gem balance,
enter the amount to add, review the resulting balance and apply. Restart the
backend from **Services** before reopening the game. [Dashboard guide](dashboard.md#account-consumables-and-mastery)

The administrative currency commands have been retired. Existing balances and
historical grant receipts stay in the account database. There is no longer a
CLI for granting Festival points or listing historical currency grants.

The `admin` command still supports granting, listing and removing fixed-stat
test pins. [Test-pin commands](test-items.md)
