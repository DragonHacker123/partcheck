# Check files

A check file is a YAML file that names a part and says how to test it. End its name in
`.partcheck.yaml` so that pytest finds it.

```yaml
version: 1
part: bracket.step
material: aluminium-6061-t6
fix: top
load:
  - {faces: right, force: [0, 0, -100]}
  - {faces: {radius: 4 mm}, pressure: 0.5 MPa}
require:
  safety_factor: ">= 2"
  max_displacement: "<= 0.5 mm"
  first_frequency: ">= 200 Hz"
```

| Key | Needed | Meaning |
|---|---|---|
| `version` | no | version of this format; `1` if left out |
| `part` | yes | the STEP file, relative to the folder that holds the check file |
| `material` | yes | a built-in name, or your own properties |
| `fix` | yes | one fixture, or a list |
| `load` | for `safety_factor` and `max_displacement` | one load, or a list |
| `require` | yes | at least one requirement |
| `settings` | no | limits on the effort spent |

A key that partcheck does not know is an error, and so is a key given twice. The file is
plain data: nothing in it is evaluated. YAML aliases (`*name`) are not supported.

## Editor support

The [JSON Schema](../src/partcheck/partcheck-v1.schema.json) gives completion and checking in
editors that use the YAML language server, such as VS Code with the YAML extension. Put this
on the first line:

```yaml
# yaml-language-server: $schema=https://raw.githubusercontent.com/opensourcedragon/partcheck/main/src/partcheck/partcheck-v1.schema.json
```

partcheck checks a little more than the schema can, such as whether the part exists.

## Units

A bare number is in the default unit. To use another, write it after the number: `2 kN`.
A unit of the wrong kind is an error. Case matters: `MPa`, not `mpa`.

| Quantity | Default | Also accepted |
|---|---|---|
| length | `mm` | `um`, `cm`, `m`, `in` |
| force | `N` | `kN`, `MN`, `kgf`, `lbf` |
| pressure, stress, stiffness | `MPa` | `Pa`, `kPa`, `GPa`, `N/mm2`, `N/mm^2`, `bar`, `psi`, `ksi` |
| frequency | `Hz` | `kHz` |
| density | `kg/m3` | `kg/m^3`, `g/cm3`, `g/cm^3` |
| time | `s` | `min`, `h` |

In a list, each number has its own unit: `[0, 0, -2 kN]`. A STEP file states its own unit of
length, and partcheck converts it.

## Material

| Name | Yield, MPa | E, MPa | Yield is the minimum from |
|---|---|---|---|
| `aluminium-6061-t6` | 240 | 68 900 | ASTM B209M, minimum 0.2% yield strength of 6061-T6 sheet and plate; sheet and plate; not within about 25 mm of a weld |
| `stainless-304` | 205 | 193 000 | ASTM A240, minimum 0.2% yield strength of type 304, annealed; annealed only; cold working raises the yield strength |
| `steel-s235` | 235 | 210 000 | EN 10025-2, minimum yield strength ReH for a nominal thickness up to 16 mm; up to 16 mm thick |
| `steel-s275` | 275 | 210 000 | EN 10025-2, minimum yield strength ReH for a nominal thickness up to 16 mm; up to 16 mm thick |
| `steel-s355` | 355 | 210 000 | EN 10025-2, minimum yield strength ReH for a nominal thickness up to 16 mm; up to 16 mm thick |
| `titanium-ti6al4v` | 828 | 113 800 | ASTM B265, minimum 0.2% yield strength of grade 5, annealed; annealed only |

`partcheck materials` lists all their properties. An unknown name is an error; there is never
a default material. For any other, give all five of these:

```yaml
material:
  name: supplier batch 12
  youngs_modulus: 71 GPa
  poissons_ratio: 0.33
  density: 2700 kg/m3
  yield_strength: 260 MPa
```

## Choosing faces

The simplest selector is a side of the part's bounding box. It means the faces that lie flat
on that side.

| Side | Also written | |
|---|---|---|
| `top` | `zmax` | highest Z |
| `bottom` | `zmin` | lowest Z |
| `right` | `xmax` | highest X |
| `left` | `xmin` | lowest X |
| `back` | `ymax` | highest Y |
| `front` | `ymin` | lowest Y |

Otherwise, describe the faces. A face must meet every criterion given.

| Key | Meaning |
|---|---|
| `at` | a side, as above |
| `kind` | `plane`, `cylinder`, `cone`, `sphere` or `torus` |
| `normal` | flat, and facing this way, such as `[0, 0, 1]` |
| `radius` | cylinder or sphere of this radius |
| `nearest` | of the faces left, the one closest to this point |
| `count` | the number of faces you expect; any other number is an error |

The report lists the faces that each fixture and load was applied to. A `nearest` point need not be
exact, but one that is above or below the flat face that it chose is an error, because it can mean a
mistyped point or unit. It is only a warning if you give another criterion too, such as `normal`, or if
the face is curved.

`partcheck inspect part.step` prints a selector for each face. Faces cannot be chosen by index,
because the numbers change when the part does. If nothing matches, the error lists every face.

## Fixtures

A fixture holds faces still. It is a selector, with `axes` if only some directions are held:

```yaml
fix:
  - bottom
  - {faces: left, axes: [x]}  # a frictionless support, or a symmetry plane
  - {radius: 4, axes: [x, y]}  # the selector may also be written straight in
```

## Loads

A load has faces, and either a `force` or a `pressure`:

- `force`: the total force `[x, y, z]`, spread evenly over the area of the faces.
- `pressure`: acts along the surface normal at every point. Positive pushes into the material.

A load cannot push on a face in a direction in which it is held. The support would take that load instead
of the part, so it is an error.

All loads act at the same time.

## Requirements

| Key | Write | Compares |
|---|---|---|
| `safety_factor` | `">= 2"` | yield strength over peak von Mises stress; at least 1 |
| `max_displacement` | `"<= 0.5 mm"` | the largest movement anywhere in the part |
| `first_frequency` | `">= 100 Hz"` | the first natural frequency of the part, held but not loaded |

If the stress is above yield, `max_displacement` cannot pass, because the part would move further than
calculated.

Keep the quotes: `>` has a meaning of its own in YAML.

## Settings

| Key | Default | Meaning |
|---|---|---|
| `max_nodes` | `100000` | the largest mesh to solve; a lower limit is faster, but more often inconclusive |
| `timeout` | `30 min` | for each run of Gmsh or CalculiX |
