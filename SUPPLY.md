# Private purchasing workflow

This optional mode is for an internal operator. Keep supplier exports, underlays, approved profiles and generated quotes outside any repository, shared document service or support log. MCP responses can include commercial terms. Only enable this mode for a trusted private client. The server has no login automation, network price collector, order function or email tool.

## Run

Start `autocad-pv-mcp --underlay roof.dxf --supply private/inputs.json --output-dir private/drafts` with an existing private output directory. Supply profiles are operator-owned and loaded at process startup. Provide only trusted files, bounded in size, with a matching SHA-256 digest. Reload the server after changing the profile or its sources. Removing the supply argument removes all five tools.

1. Export an account-specific net price list. Normalize it into a supported format and verify the units, tax basis, freight, expiry date and model codes. Use literal text for product codes with leading zeros.
2. Keep every accepted revision and reference it in the profile. A SHA-256 protects the bytes only. A trusted operator reviews the interpretation and approves active products, rates and terms. A document cannot approve itself.
3. Inspect `pv_supplier_catalog`, `pv_price_history` and `pv_supplier_compare`. Check the options and exclusions for each supplier. Comparisons use the server's local calendar date.
4. Call `pv_propose` and then `pv_supplier_quote` with the returned proposal ID. The private response includes a bill fingerprint, gaps and covered costs. The quantities match the exported CAD takeoff. Distinct projected XY distance is a geometric metric.
5. Check route factors and actual cable types, mounting, protection, services, delivery and omissions. Add a scope review keyed by the exact fingerprint. Restart, recompute the proposal, review the private result and use `pv_export_offer` to write a new Polish HTML draft. Review all documents manually before sending anything. The draft includes the SKU, required quantities, validity and net selling total. Never use private outputs in place of that draft.

## Tables

Supply CSV in UTF-8 or Windows-1250, XLSX with a single selected sheet, or text PDF with a delimited table and header on **every** page. Choose a semicolon (default), comma, tab or vertical bar. Spreadsheet formulas, percentage formatting, ambiguous headers, scans and free-form PDF tables require normalization first. Use percentage points (e.g. 7.5 for seven and a half percent). Files are limited to 32 MB. Read only trusted local documents. PDF and workbook parsers are not a sandbox.

- `part` requires `sku;unit`. Optional fields include brand, name, article, vendor, group, wp, width_mm, height_mm and ac_w. The SKU must uniquely identify the reviewed part across suppliers. Store the vendor article mapping separately for each vendor when supplied. Units are pcs, m, pack, h and set.
- `card` references a technical PDF with explicit identifiers. The result records matching page numbers. A text match alone does not establish product compatibility. Confirm technical parameters in the part table.
- `price` requires `sku;unit;net;vendor;currency;basis;start;end;freight`. Optional fields include group, brand, article, pack, moq, stock, max_qty and lead_days. Use `fixed` for account prices after discounts, `contract` to apply a separate dated term, or `list` for an explicitly accepted undiscounted rate. Use ISO dates and an explicit per-line freight amount in the price currency. Zero means verified inclusion or free shipping. Quoted stock is optional. Verify actual availability before purchase.
- `term` requires `vendor;discount;start;end` and optional group matching the contract group exactly. No stacking. Use an operator-supplied same-day `fx` object such as `{"date":"2031-02-20","EUR":"4.15"}` in the profile for a PLN conversion.
- `history` requires `sku;unit;net;vendor;currency;start`. Only for reference. It never supplies a purchase price.

A vendor's newest effective revision takes priority. Conflicts and expired revisions exclude the vendor. A later future revision cannot displace today's valid price. Multiple active tiers with the same start require prior review and normalization. Lowest total net cost wins per identical part after order minima, pack rounding, discounts, per-line freight and currency conversion. Lead time breaks cost ties. This is a per-line comparison without bundled freight optimization. The estimate does not change the electrical design. Aggregate identical lines before rounding purchase quantities. Apply margin to the net selling price and round the selling total up to the nearest grosz.

## Synthetic configuration

Replace all placeholders and verify all terms. File names are relative to the profile directory. Defaults fill missing fields and must agree with the source. For each bill the operator explicitly checks scope. Omitting that review, margin, confirmed cable mapping or a purchase price prevents draft export.

```json
{
  "sources": [
    {"kind":"part","file":"parts.csv","sha256":"<digest>","approved":true},
    {"kind":"card","file":"card.pdf","sha256":"<digest>","sku":"Panel-500","identifiers":["Panel-500"]},
    {"kind":"price","file":"rates.xlsx","sheet":"Net","sha256":"<digest>","approved":true,
     "defaults":{"vendor":"Example","currency":"PLN","basis":"fixed","start":"2031-02-20","end":"2031-02-20","freight":"0"}}
  ],
  "margin_pct":"17",
  "bills":{
    "<bill fingerprint>":{
      "scope_reviewed":true,
      "cables":{"DC":{"sku":"Wire-A","factor":2},"AC":{"sku":"Wire-B","factor":1}},
      "extras":[{"sku":"Service","unit":"h","quantity":20}]
    }
  }
}
```

All examples are fictitious. Cable factors, stock, margins and prices must be reviewed independently for each job.
