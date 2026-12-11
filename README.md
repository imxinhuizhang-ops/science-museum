# Science Museum Group — Information Age Interactive Kiosk

An interactive kiosk display application for the **Information Age** galleries at the Science Museum Group, designed to showcase and promote the museum’s digitised collection of **Computing & Data Processing** exhibits.

> **Project Status:** Initial repository setup. This repository currently contains the exhibit dataset (`comp-exhibits.csv`) and documentation. The kiosk application source code will be added in subsequent development steps.

---

## How the Software Works

The kiosk application is designed around a simple, visitor-friendly data-driven pipeline built on top of the museum's digitised collection metadata:

### 1. Data Ingestion (`comp-exhibits.csv`)
On startup, the application loads exhibit records from `comp-exhibits.csv` (1,089 records in the `Computing & Data Processing` category). Each row represents one museum object with the following fields:

| Column | Purpose in the Kiosk |
| --- | --- |
| `uid`, `identifier` | Unique Science Museum Group collection ID and accession number |
| `title`, `description` | Exhibit headline and curatorial summary shown on cards and detail pages |
| `category` | Collection category (`Computing & Data Processing`) |
| `object_name`, `material` | Object classification and physical materials (often `;`-separated) |
| `date`, `place`, `maker` | Historical timeline, origin, and manufacturer/creator metadata |
| `image`, `image_url` | Thumbnail filename and remote image URL (`coimages.sciencemuseumgroup.org.uk`) |
| `image_licence`, `image_licence_url`, `image_copyright`, `image_credit` | Rights, licensing (e.g., `CC BY-NC-SA 4.0`), and attribution displayed with each image |

The loader normalises missing optional fields (some records omit `date`, `place`, `material`, or `maker`) and splits semicolon-delimited values for filtering and tagging.

### 2. Visitor Kiosk Workflow
1. **Attract / Welcome Screen:** Displays featured exhibits from the collection to invite gallery visitors to interact with the touchscreen.
2. **Browse, Search & Filter:** Visitors can search across titles and descriptions or filter exhibits by:
   - **Object type** (`object_name`, e.g., mainframe, personal computer, calculator, circuit board)
   - **Maker** (`maker`, e.g., Ferranti, National Physical Laboratory, IBM, Elliott-Automation)
   - **Era / Date** (`date`) and **Place of origin** (`place`)
3. **Exhibit Detail View:** Selecting an exhibit opens a full view displaying its image (`image_url`), accession `identifier`, description, materials, maker, date, and place, alongside required `image_credit`, `image_copyright`, and `image_licence` attribution.
4. **Idle Reset:** After a period of visitor inactivity, the kiosk automatically returns to the welcome screen ready for the next visitor.

---

## Repository Structure

```text
science-museum/
├── comp-exhibits.csv   # Digitised Computing & Data Processing exhibit dataset (1,089 records)
└── README.md           # Project overview and software architecture documentation
```

---

## Getting Started (Local Development)

1. Clone or open the repository:
   ```bash
   git clone <repository-url>
   cd science-museum
   ```
2. Verify the dataset is present at the repository root (`comp-exhibits.csv`).
3. *(Next steps)* Add the kiosk application code, dependencies, and launch instructions here once the implementation stack is chosen.
