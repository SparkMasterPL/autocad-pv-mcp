"""Sourced equipment and bounded screening. No site or price defaults."""
from collections import Counter
from dataclasses import dataclass
from math import ceil
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from .dc import Design, Limits, Positive, design
from .routes import length

TRINA = ("https://static.trinasolar.com/sites/default/files/"
         "Datasheet_Vertex%20S%2B_NEG9R.28_EN_2024_C_web.pdf#page=2")
HUAWEI = "https://solar.huawei.com/dam/asset/view/1e029d00296a4b87a9823fd083db547e.pdf#page=2"
NEXANS = ("https://latrivenetacavi.nexans.com/en/products/industrial-and-logistics/"
          "industrial-Dca-class/NPE%C2%AE-SUN-P38533/product~")
MODULES = {
    f"TSM-{wp}NEG9R.28": dict(wp=wp, width_mm=1134, length_mm=1762, vmp_mv=vmp,
                            imp_ma=imp, voc_mv=voc, isc_ma=isc, voc_ppm_per_c=-2400,
                            manufacturer="Trina Solar", source=TRINA)
    for wp, vmp, imp, voc, isc in (
        (440, 44000, 10010, 52200, 10670), (445, 44300, 10050, 52600, 10710),
        (450, 44600, 10090, 52900, 10740), (455, 45000, 10110, 53400, 10770))
}
INVERTERS = {
    f"SUN2000-{kw}KTL-L1": dict(ac_w=kw*1000, recommended_pv_wp=wp,
                               width_mm=365, height_mm=375, depth_mm=156,
                               dc_ceiling_mv=600000, mppt_min_mv=90000, mppt_max_mv=560000,
                               input_max_ma=12500, input_isc_max_ma=18000, trackers=2,
                               start_mv=100000, manufacturer="Huawei", source=HUAWEI)
    for kw, wp in ((3, 4500), (4, 6000), (5, 7500), (6, 9000))
}
CABLES = {
    area: dict(name="Nexans NPE SUN PLUS H1Z2Z2-K", r20_mohm_km=r,
               article=code, source=NEXANS+code+"~.html")
    for area, r, code in ((4, 5090, "038021106"), (6, 3390, "038023102"))
}
CATALOG = dict(modules=MODULES, inverters=INVERTERS, cable_mm2=CABLES)

Nonnegative = Annotated[int, Field(strict=True, ge=0, le=10_000_000)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Scenario(Input):
    module: str
    inverter: str
    min_cell_c: Annotated[int, Field(strict=True, ge=-40, le=25)]
    voc_margin_permille: Annotated[int, Field(strict=True, ge=0, le=500)]
    vmp_min_mv: Positive
    vmp_max_mv: Positive
    imp_max_ma: Positive
    isc_design_ma: Positive
    envelope_width_mm: Positive
    envelope_height_mm: Positive
    route_clearance_mm: Positive

    def limits(self, plan):
        mod = MODULES.get(self.module)
        inv = INVERTERS.get(self.inverter)
        if not mod or not inv:
            raise ValueError("Unknown catalog part")
        if (plan.watt != mod["wp"] or sorted(plan.physical_mm or (plan.width, plan.height)) !=
                [mod["width_mm"], mod["length_mm"]]):
            raise ValueError("Module footprint or nameplate differs from layout")
        if (self.envelope_width_mm < inv["width_mm"] or self.envelope_height_mm < inv["height_mm"]
                or self.imp_max_ma < mod["imp_ma"] or self.isc_design_ma < mod["isc_ma"]
                or not self.vmp_min_mv <= mod["vmp_mv"] <= self.vmp_max_mv):
            raise ValueError("Design envelope excludes catalog data")
        scale = 1_000_000 + mod["voc_ppm_per_c"] * (self.min_cell_c - 25)
        voc = up(mod["voc_mv"] * scale * (1000+self.voc_margin_permille), 10**9)
        return Limits(voc_cold_mv=voc, dc_capacity_wp=inv["recommended_pv_wp"],
                      **{k: inv[k] for k in ("dc_ceiling_mv", "mppt_min_mv", "mppt_max_mv",
                                             "input_max_ma", "input_isc_max_ma", "trackers")},
                      **self.model_dump(exclude={"module", "inverter", "min_cell_c",
                                                 "voc_margin_permille"}))


class CableStudy(Input):
    # Corrected current capacities. Zero excludes an option.
    iz4_ma: Nonnegative
    iz6_ma: Nonnegative
    resistance_permille: Annotated[int, Field(strict=True, ge=1000, le=2000)]
    drop_limit_bp: Annotated[int, Field(strict=True, ge=1, le=1000)]
    extra_per_end_mm: Nonnegative
    jumper_per_string_mm: Nonnegative
    other_loop_mohm: Nonnegative
    spare_pct: Annotated[int, Field(strict=True, ge=0, le=100)]


class Prices(Input):
    basis: Literal["example", "operator"]
    module_gr: Positive
    inverter_gr: Positive
    cable4_gr_m: Positive
    cable6_gr_m: Positive
    mounting_gr_module: Nonnegative
    labor_gr_module: Nonnegative
    other_gr_total: Nonnegative


def up(n, d):
    return (n+d-1)//d


def select(c, limits, spec):
    # Both terminal paths are already counted. No factor of two on this sum.
    ends = ceil(length(c.first) + length(c.last))
    installed = ends + 2*spec.extra_per_end_mm + spec.jumper_per_string_mm
    voltage = len(c.ids) * limits.vmp_min_mv
    for area, iz in ((4, spec.iz4_ma), (6, spec.iz6_ma)):
        if iz < limits.isc_design_ma:
            continue
        r = CABLES[area]["r20_mohm_km"]
        # mV rounded upwards, including the operator's separate loop resistance.
        drop = up((r * installed * spec.resistance_permille
                   + spec.other_loop_mohm * 10**9) * limits.imp_max_ma, 10**12)
        if (drop * 10000 <= spec.drop_limit_bp * voltage
                and voltage - drop >= limits.mppt_min_mv):
            return dict(string=c.label, area_mm2=area, xy_ends_mm=ends, installed_mm=installed,
                        iz_ma=iz, drop_mv=drop, drop_percent=round(100*drop/voltage, 4),
                        vmp_received_min_mv=voltage-drop)
    raise ValueError(f"{c.label} has no eligible cable. Check ampacity, drop and MPPT margin")


def takeoff(dc, case, cables, settings, prices):
    counts = Counter()
    for c in cables:
        counts[c["area_mm2"]] += c["installed_mm"]
    n = len(dc.plan.origins)
    items = [(case.module, n, "szt.", "module_gr"),
             (case.inverter, len(dc.positions), "szt.", "inverter_gr")]
    for area, mm in sorted(counts.items()):
        metres = up(mm * (100 + settings.spare_pct), 100000)
        items.append((f"H1Z2Z2-K 1x{area} mm2", metres, "m", f"cable{area}_gr_m"))
    items += [("Konstrukcja", n, "kpl.", "mounting_gr_module"),
              ("Montaż", n, "szt.", "labor_gr_module"),
              ("Pozostałe koszty", 1, "kpl.", "other_gr_total")]
    lines = []
    for name, qty, unit, field in items:
        rate = getattr(prices, field) if prices else None
        lines.append(dict(item=name, quantity=qty, unit=unit, rate_gr=rate,
                          net_gr=rate*qty if prices else None))
    return lines


@dataclass(frozen=True)
class Package:
    dc: Design
    case: Scenario
    settings: CableStudy
    prices: Prices | None
    cables: list
    lines: list
    evidence: dict

    def summary(self):
        return dict(**self.dc.summary(), module=self.case.module, inverter=self.case.inverter,
                    peers=self.evidence, cable_metres={r["item"]: r["quantity"] for r in self.lines
                                                       if r["unit"] == "m"},
                    price_basis=self.prices.basis if self.prices else "unpriced",
                    net_pln_gr=sum(x["net_gr"] for x in self.lines) if self.prices else None)


def engineer(plan, case, candidates, settings, prices=None, reference=None):
    from .peers import reconcile
    limits = case.limits(plan)
    dc = design(plan, limits, candidates)
    evidence = reconcile(dc, reference or {})
    cables = [select(c, limits, settings) for c in dc.circuits]
    lines = takeoff(dc, case, cables, settings, prices)
    return Package(dc, case, settings, prices, cables, lines, evidence)
