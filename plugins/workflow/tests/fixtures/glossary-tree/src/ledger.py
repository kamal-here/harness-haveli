class OrderLedger:
    def settle_order(self, order_id):
        ledger_entry = LedgerEntry(order_id)
        return ledger_entry
