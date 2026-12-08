"""Validate one locally supplied processor payout CSV and reconcile its net settlements."""
import csv
from decimal import Decimal, localcontext
import io
import re

from ar_statement_csv import FIELD, MAX_BYTES
from company import valid_label
from receivables import amount, day
from verify_archive import require


HEADER = "payout,bank_reference,settled,currency,receipt,received,gross,fee"
RECORD = re.compile(FIELD + "(?:," + FIELD + "){7}")
ZERO_FEE = re.compile(r"0(?:\.0{1,6})?")


def parse_payouts(raw: bytes):
    require(isinstance(raw, bytes) and 0 < len(raw) <= MAX_BYTES, "payout CSV requires 1 to 131072 UTF-8 bytes")
    stream = io.StringIO(raw.decode("utf-8-sig"), newline="")
    require(stream.readline().rstrip("\r\n") == HEADER, "payout header must match the eight documented columns")
    batches, references, receipts = {}, set(), set()
    with localcontext() as ctx:
        # At most 100 positive, 12-integer / 6-fractional-digit amounts per batch.
        ctx.prec = 28
        for number, line in enumerate(stream, 2):
            require(number <= 501, "payout source exceeds 500 items")
            line = line.rstrip("\r\n")
            require(RECORD.fullmatch(line), f"invalid eight-column payout CSV record at line {number}")
            payout, reference, settled, currency, receipt, received, gross_cell, fee_cell = next(
                csv.reader([line], strict=True))
            valid_label(payout, "payout ID")
            valid_label(reference, "bank reference")
            valid_label(receipt, "receipt ID")
            require(receipt not in receipts, "receipt reused in payout source")
            require(day(received) <= day(settled), "receipt date is later than payout settlement")
            require(re.fullmatch(r"[A-Z]{3}", currency), "expected three-letter uppercase currency")
            gross = amount(gross_cell)
            fee = Decimal(fee_cell) if ZERO_FEE.fullmatch(fee_cell) else amount(fee_cell)
            require(fee <= gross, "item fee exceeds gross amount")
            if payout not in batches:
                require(reference not in references, "bank reference reused across payouts")
                references.add(reference)
                batches[payout] = {"payout": payout, "bank_reference": reference, "settled": settled,
                                   "currency": currency, "gross": Decimal(0), "fees": Decimal(0), "items": []}
            batch = batches[payout]
            require((reference, settled, currency) == (batch["bank_reference"], batch["settled"], batch["currency"]),
                    "bank reference, settlement date or currency differs within payout")
            require(len(batch["items"]) < 100, "payout exceeds 100 items")
            batch["items"].append({"receipt": receipt, "received": received, "gross": gross, "fee": fee})
            batch["gross"] += gross
            batch["fees"] += fee
            receipts.add(receipt)
        require(bool(batches), "payout CSV needs at least one item")
        for batch in batches.values():
            batch["net"] = batch["gross"] - batch["fees"]
            require(batch["net"] > 0, "payout net must be positive")
    return batches
