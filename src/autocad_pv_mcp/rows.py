"""Uniform projected tables in independent local XY coordinates, all in mm."""
from math import cos, radians, sin

from pydantic import BaseModel, ConfigDict, Field

from .rebuild import Coord, Feature, Key, Sheet


class Rows(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: Key
    module_wp: int = Field(ge=1, le=3000)
    width_mm: int = Field(ge=100, le=5000)
    projected_depth_mm: int = Field(ge=100, le=5000)
    gap_mm: int = Field(ge=0, le=10000)
    pitch_mm: int = Field(ge=100, le=100000)
    row_count: int = Field(ge=1, le=20000)
    modules_per_string: int = Field(ge=2, le=100)
    strings_per_row: int = Field(ge=1, le=100)
    strings_per_inverter: int = Field(ge=1, le=100)
    origin_mm: tuple[Coord, Coord]
    angle_deg: Coord = Field(ge=-360, le=360)

    def layout(self):
        n = self.row_count * self.strings_per_row * self.modules_per_string
        if n > 20000 or self.pitch_mm < self.projected_depth_mm:
            raise ValueError("Check count and projected pitch")
        c, s = cos(radians(self.angle_deg)), sin(radians(self.angle_deg))
        w, d = self.width_mm, self.projected_depth_mm

        def point(x, y):
            return self.origin_mm[0] + x*c - y*s, self.origin_mm[1] + x*s + y*c

        features = []
        for j in range(self.row_count * self.strings_per_row):
            row, col = divmod(j, self.strings_per_row)
            inverter, circuit = divmod(j, self.strings_per_inverter)
            tag = f"I{inverter+1}.S{circuit+1}"
            path = []
            y = row * self.pitch_mm
            for i in range(self.modules_per_string):
                x = (col*self.modules_per_string + i) * (w+self.gap_mm)
                path.append(point(x+w/2, y+d/2))
                features.append(Feature(key=f"{tag}.{i+1}", kind="MODULE", wp=self.module_wp,
                                        xy=[point(x, y), point(x+w, y), point(x+w, y+d), point(x, y+d)]))
            features.append(Feature(key=tag, kind="STRING", xy=path))
        return Sheet(name=self.name, expected_modules=n, expected_wp=n*self.module_wp, features=features)
