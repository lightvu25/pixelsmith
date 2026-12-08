# PIXELSMITH
# MASTER PRODUCT IMPROVEMENT & QUALITY TRANSFORMATION PLAN

**Document Type:** Master Product Development Proposal  
**Status:** PROPOSED – FOR OWNER REVIEW  
**Scope:** Existing Pixelsmith Repository  
**Strategic Direction:** Intelligent Game-Art Production System  
**Primary Priorities:** Visual Quality, Pixel Integrity, Animation Intelligence, Production Reliability

---

# 0. EXECUTIVE SUMMARY

## 0.1. Mục tiêu của kế hoạch

Pixelsmith đã hình thành được một nền tảng tương đối tốt cho việc tạo và chỉnh sửa pixel art bằng AI Agent. Hệ thống có Python CLI, Agent Skill, `.pgrid`, `.patch`, palette management, animation workflow, semantic anatomy, render layers và các cơ chế kiểm tra dữ liệu đầu ra.

Tuy nhiên, vấn đề lớn nhất hiện nay là khoảng cách giữa khả năng kiểm soát cấu trúc kỹ thuật và chất lượng hình ảnh thực tế.

Các kiểm tra có thể xác nhận một sprite tuân thủ palette, animation có cấu trúc hợp lệ, part ownership không bị vi phạm và layer export giữ nguyên ảnh composite. Nhưng những điều đó không bảo đảm sprite đẹp, các anatomical parts dễ nhận biết hoặc animation có chuyển động tự nhiên.

Vấn đề này đã bộc lộ rõ qua các animation:

- `claw_strike_vslice`: chuyển động tấn công chưa rõ ràng, thay đổi ở một số vùng cơ thể gây nhiễu.
- `sword_slash`: chuyển động của vũ khí thiếu phối hợp với thân người và các khớp.
- `idle_breathe`: chưa có xác nhận trực tiếp về chất lượng khi phát animation thực tế.

Do đó, hướng phát triển tiếp theo không nên chỉ là bổ sung thêm CLI, validator hoặc tài liệu tham khảo.

**Mục tiêu là biến Pixelsmith thành một hệ thống có khả năng lập kế hoạch hình ảnh, tạo sprite chất lượng cao, chỉnh sửa có kiểm soát, tạo animation tốt và chứng minh được chất lượng của sản phẩm cuối cùng.**

## 0.2. Định vị sản phẩm mục tiêu

Pixelsmith sẽ phát triển theo định vị:

**Intelligent Game-Art Production System**

Một hệ thống hỗ trợ toàn bộ quy trình:

Visual Brief → Visual Planning → Sprite Authoring → Pixel Editing → Anatomy & Layers → Animation → Visual QA → Evidence-based Repair → Asset Export.

Pixelsmith không cần tái tạo toàn bộ kiến trúc WebGL2 của Pixelcore.

Thay vào đó, sản phẩm cần tập trung vào các lợi thế có khả năng tạo giá trị riêng:

1. Structured Pixel Editing.
2. Visual Planning và Visual QA.
3. Semantic Anatomy và Part Ownership.
4. Anatomy-consistent Animation.
5. Pixel-level Provenance.
6. Evidence-based Localized Repair.
7. Editable and Reproducible Game-Asset Delivery.

## 0.3. Kết quả cuối cùng kỳ vọng

Sau khi hoàn thành kế hoạch:

- AI Agent có thể chuyển brief thành visual plan có cấu trúc.
- Sprite được tạo theo silhouette, anatomy, materials, palette và visual constraints đã xác định.
- Hệ thống nhận biết được pixel lỗi và truy được nguồn gốc.
- AI có thể sửa một part hoặc một vùng mà không làm hỏng những vùng khác.
- Animation có key poses rõ ràng và chuyển động phối hợp giữa các bộ phận.
- Visual QA phân biệt được lỗi pixel, lỗi cấu trúc, lỗi motion và giới hạn đánh giá nghệ thuật.
- Người dùng có công cụ trực quan để xem xét, đánh giá và chấp nhận output.
- Asset có thể được xuất và tiếp tục chỉnh sửa trong những công cụ chuyên nghiệp.
- Chất lượng đầu ra được chứng minh qua benchmark độc lập, không chỉ qua số lượng test PASS.

---

# 1. CURRENT PROJECT ASSESSMENT

## 1.1. Tổng quan dự án hiện tại

Dựa trên repository, README, SKILL và các tài liệu kỹ thuật của Pixelsmith, hệ thống hiện tại có ba thành phần chính:

### A. Python CLI

Chịu trách nhiệm thực hiện các thao tác kỹ thuật:

- Chuyển đổi hình ảnh thành pixel grid.
- Chỉnh sửa grid và palette.
- Áp dụng patch.
- Render sprite và animation.
- Kiểm tra consistency.
- Quản lý anatomy và layers.
- Xuất sprite sheet, GIF, PNG và manifest.

### B. AI Agent Skill

Đóng vai trò điều phối AI Agent:

- Tiếp nhận yêu cầu.
- Thu thập brief.
- Đọc project configuration.
- Tham khảo hướng dẫn pixel art.
- Lập kế hoạch chỉnh sửa.
- Gọi CLI để thực hiện các thao tác.
- Quan sát output.
- Sửa các lỗi phát hiện được.

### C. Project Data and Reference System

Chứa dữ liệu phục vụ việc tạo hình:

- `.pgrid`.
- `.patch`.
- `brief.json`.
- `style.json`.
- `anatomy.json`.
- `layers.json`.
- Palette definitions.
- Visual references.
- Animation specifications.
- Tests và evaluation assets.

Ba thành phần này tạo nên nền tảng hiện tại. Tuy nhiên, mối liên hệ giữa visual intent, dữ liệu cấu trúc và đánh giá chất lượng nghệ thuật vẫn chưa hoàn thiện.

## 1.2. Đánh giá các module hiện có

| Module | Vai trò hiện tại | Điểm mạnh | Hạn chế hoặc khoảng trống |
|---|---|---|---|
| `brief.py` | Quản lý yêu cầu và cấu hình | Có cấu trúc đầu vào | Chưa phải visual design contract đầy đủ |
| `grid.py` | Biểu diễn pixel grid | Phù hợp chỉnh sửa chính xác | Không tự bảo đảm chất lượng hình ảnh |
| `patch.py` | Chỉnh sửa có mục tiêu | Có thể kiểm soát từng thao tác | Chưa đủ provenance và repair diagnosis |
| `palette.py` | Quản lý palette | Palette lock và preset | Chưa có material-aware palette validation hoàn chỉnh |
| `clean.py` | Làm sạch và chuyển đổi ảnh | Hỗ trợ xử lý đầu vào | Chất lượng phụ thuộc đáng kể vào nguồn ảnh và quá trình chuyển đổi |
| `anim.py` | Xử lý animation | Tạo frame và build output | Không tự lập kế hoạch chuyển động có chất lượng |
| `animlint.py` | Kiểm tra animation | Phát hiện một số inconsistency | Chưa đánh giá đủ motion mechanics và visual readability |
| `anatomy.py` | Semantic anatomy | Parts, joints, topology, contact | Chưa bảo đảm chuyển động trông tự nhiên |
| `layers.py` | Render layers và underpainting | Hỗ trợ nhân vật nhiều bộ phận | Cần cải thiện diagnosis cho các lỗi pixel và compositing |
| `export_layers.py` | Layered asset export | Có manifest và composite verification | Native editable project export chưa hoàn thiện |
| `cli.py` | Điều phối command-line | Workflow có thể tái sử dụng | Cần mở rộng các visual workflow chuyên biệt |
| `SKILL.md` | Điều phối AI Agent | Đã có quy trình và inspection rules | Cần liên kết chặt hơn giữa planning, QA, repair và acceptance |
| `references/` | Kiến thức pixel art | Có visual discipline và task-based routing | Chưa biến mọi kiến thức quan trọng thành năng lực kiểm tra hoặc sửa lỗi |

Tài liệu hiện có đã thể hiện một số quy tắc rất tốt: master sprite cần được phê duyệt trước animation, phải xem từng frame ở độ phân giải gốc và lint không thể thay thế đánh giá nghệ thuật.

Vấn đề là phải biến những nguyên tắc đó thành quy trình có thể kiểm tra và thực thi nhất quán.

## 1.3. Những năng lực hiện có

### Static Sprite Authoring

Đã có nền tảng:
- `.pgrid`.
- `.patch`.
- `clean`.
- `show`.
- `lint`.
- `palette`.
- Brief và style configuration.

Đây là phần nên tiếp tục củng cố, không nên viết lại toàn bộ.

### Animation Workflow

Đã có:
- Animation specification.
- Key-pose workflow.
- Patch-based frame editing.
- Frame timing.
- Contact sheet.
- Diff sheet.
- GIF và sprite sheet output.
- Animation lint.

Điểm yếu: animation authoring và motion planning chưa đủ mạnh để bảo đảm action readability, anatomy coordination và natural motion.

### Anatomy and Layered Workflow

Đã có nền tảng:
- Semantic parts.
- Joints và attachments.
- Ownership.
- Render segments.
- Layer ordering.
- Underpainting.
- Rig lock.
- Layered PNG manifest.

Điểm yếu: topology đúng không đồng nghĩa với animation đúng. Hệ thống vẫn cần kiểm tra chất lượng hình ảnh và chuyển động trong ngữ cảnh thực tế.

### Visual Reference Workflow

Đã có:
- Visual index.
- Task-based reference routing.
- Visual discipline.
- Reference quality và licensing rules.

Điểm yếu: nhiều hướng dẫn vẫn dừng ở mức chỉ dẫn cho AI Agent, chưa tác động trực tiếp vào authoring và validation.

### Asset Delivery

Đã có:
- PNG.
- GIF.
- Sprite sheet.
- Animation metadata.
- Layered PNG.
- Manifest verification.

Chưa hoàn thiện:
- Native Aseprite writer/reader.
- Unity layered importer.
- Các integration workflow chuyên nghiệp khác.

## 1.4. Trạng thái Choreography

Choreography là năng lực cần được tích hợp vào Pixelsmith hiện tại, không phải một dự án độc lập phải tồn tại trong một clone riêng.

Những thiết kế và kết quả đã được thảo luận trước đây gồm:
- Frozen Choreography V1 schema.
- Qualitative beat × part/group motion planning.
- Deterministic patch application.
- Ownership-aware validation.
- Pin enforcement.
- Editability verification.
- Provenance.
- Multi-rig and multi-action generalization.
- Review-pack workflow.

Agent trước đó từng báo cáo M0-B–M5 hoàn thành. Tuy nhiên, các animation đầu ra đã bị owner từ chối về mặt thị giác.

Vì vậy, cần phân biệt:

1. Các nguyên tắc kiến trúc đã được chấp nhận.
2. Những phần implementation thực sự có trong source hiện tại.
3. Những phần cần tích hợp hoặc hoàn thiện.
4. Những lỗi visual quality cần giải quyết.

Không mặc định xây lại toàn bộ Choreography từ đầu. Từng capability phải được đối chiếu với source hiện tại và tái sử dụng khi phù hợp.

---

# 2. CURRENT PROBLEMS AND ROOT-CAUSE AREAS

Đây là phần quan trọng nhất của kế hoạch.

Không nên chỉ mô tả triệu chứng rồi yêu cầu agent polish output. Cần xác định vấn đề thuộc tầng nào, hậu quả ra sao và giải quyết ở đâu.

## 2.1. P0 – Gap giữa technical validity và artistic quality

### Hiện trạng

Pixelsmith có thể kiểm tra:
- Palette.
- Grid.
- Anatomy.
- Ownership.
- Topology.
- Layers.
- Manifest.
- Pixel differences.
- Timing.
- Một số frame consistency conditions.

Nhưng những kết quả đó không chứng minh hình ảnh đẹp.

Một sprite có thể vượt hết các kiểm tra kỹ thuật nhưng vẫn:
- Có silhouette yếu.
- Không dễ nhận diện ở native resolution.
- Có các part hòa vào nhau.
- Có shading thiếu chiều sâu.
- Có pixel clusters mất trật tự.
- Có vật liệu không phân biệt được.
- Có chi tiết quá dày hoặc không cần thiết.

### Tác động

AI Agent có thể kết thúc công việc với một báo cáo PASS trong khi người dùng vẫn nhận được artwork không sử dụng được.

Đây là lỗi ở tầng quality assurance và production workflow.

### Giải pháp

Tách chất lượng thành các cấp độc lập:

1. Structural Validity.
2. Pixel Integrity.
3. Ownership and Anatomy Integrity.
4. Visual Structure.
5. Motion Quality.
6. Artistic Quality.
7. Production Readiness.

Chỉ những tiêu chí có thể đo lường mới được tự động đánh giá.

Artistic Quality phải có human review.

Mỗi loại output phải có acceptance criteria phù hợp.

**Kết quả cần đạt:** không còn báo cáo kỹ thuật PASS được diễn giải thành visual quality PASS.

## 2.2. P0 – Không có pixel-level source diagnosis hoàn chỉnh

### Hiện trạng

Owner đã quan sát các chấm pixel và cụm pixel gây nhiễu trên những vùng cơ thể không liên quan.

Chưa có đủ bằng chứng để xác định những pixel này xuất phát từ:
- Patch authoring.
- Master texture displacement.
- Ownership transfer.
- Render-layer compositing.
- Underpainting reveal.
- Color replacement.
- Incorrect transforms.
- Diff-sheet visualization.

### Tác động

Agent phải đoán lỗi, thử sửa và có thể tiếp tục tạo ra lỗi mới.

Các điều chỉnh trong `animlint.py` cũng có nguy cơ phân loại sai một số pixel thực sự bất thường.

### Giải pháp

Xây dựng Pixel Provenance System.

Mỗi pixel trong trace mode cần có những thông tin cần thiết:

- Source frame.
- Source coordinate.
- Current coordinate.
- Source part.
- Current ownership.
- Source layer.
- Visible layer.
- Operation identity.
- Operation type.
- Provenance classification.

Sử dụng stable operation ID thay vì chỉ dựa trên tên file và số dòng.

Phải phân biệt ba khái niệm:

1. Pixel ancestry: pixel xuất phát từ đâu?
2. Semantic ownership: pixel thuộc part nào?
3. Render visibility: pixel nào cuối cùng được nhìn thấy?

Một pixel có thể được dịch chuyển hoặc bị che bởi một part khác mà không phải là lỗi.

Xây dựng:
- Provenance raster.
- Trace sidecar.
- Coordinate-based diagnosis.
- Part-local correspondence.
- Motion-compensated diff.
- Compositing evidence.

Motion-compensated diff phải sử dụng mapping và ownership thực tế, không chỉ warp frame trước theo một transform giả định.

**Kết quả cần đạt:** mọi pixel bất thường trong benchmark diagnosis có thể được truy nguồn hoặc trả về INDETERMINATE với lý do cụ thể.

## 2.3. P0 – Visual Planning chưa đủ sâu

### Hiện trạng

Brief và style hiện tại giúp xác định:
- Chủ đề.
- Kích thước.
- Palette.
- Outline.
- Style.
- Animation intent.

Nhưng chưa hình thành một design contract hoàn chỉnh giữa AI Agent và renderer.

AI có thể hiểu yêu cầu bằng văn bản nhưng chưa chuyển đầy đủ ý đồ hình ảnh thành các thành phần có thể kiểm tra.

### Tác động

AI có thể:
- Chọn silhouette không phù hợp.
- Phân chia anatomical parts sai.
- Dùng vật liệu không nhất quán.
- Đặt ánh sáng không hợp lý.
- Thêm texture quá nhiều.
- Thực hiện animation không phù hợp với form ban đầu.

### Giải pháp

Xây dựng Visual Planning Engine dựa trên phương pháp phân rã của Pixelcore.

Các thành phần đề xuất:

| Thành phần | Nội dung |
|---|---|
| Plane | Chiều sâu và phân lớp |
| Shape | Silhouette và hình dạng |
| Form | Hình khối và mặt |
| Material | Vật liệu và texture |
| Light | Hướng sáng, shadow và highlight |
| Motion | Chuyển động và animation intent |

Mở rộng với các thông tin phù hợp với game sprite:

- Anatomy.
- Part relationship.
- Attachment points.
- Palette ramp.
- Pixel-cluster strategy.
- Visual constraints.
- Acceptance criteria.

Visual plan phải có khả năng liên kết với:
- `brief.json`.
- `style.json`.
- `.pgrid`.
- `anatomy.json`.
- `layers.json`.
- Animation spec.
- QA configuration.

Không đưa tất cả trường mới vào frozen Choreography V1 schema. Có thể xây dựng visual plan độc lập và liên kết bằng các path/reference tương ứng.

**Kết quả cần đạt:** AI phải có thể giải thích được nó định tạo gì, tại sao tạo như vậy và hệ thống phải kiểm tra được những phần nào của ý đồ đó.

## 2.4. P0 – Pixel Art Visual QA chưa đủ khả năng đánh giá

### Hiện trạng

Các kiểm tra hiện tại tập trung vào cấu trúc và consistency.

Một số khía cạnh quan trọng chưa được kiểm tra đầy đủ:
- Silhouette readability.
- Negative space.
- Shape language.
- Pixel cluster flow.
- Material separation.
- Value hierarchy.
- Lighting direction.
- Anatomical separation.
- Visual noise.
- Region-specific quality.

### Giải pháp

Phát triển Visual QA Engine theo ba nhóm:

**A. Pixel QA**

- Stray pixel detection.
- Connected components.
- Cluster anomalies.
- Palette compliance.
- Edge contamination.
- Alpha consistency.
- Pixel ownership.
- Localized color anomalies.

**B. Visual Structure QA**

- Silhouette analysis.
- Shape proportions.
- Anatomical separation.
- Negative space.
- Material separation.
- Value contrast.
- Shading direction.
- Region density.

**C. Motion QA**

- Pose distinctness.
- Frame consistency.
- Motion path.
- Joint continuity.
- Action phase.
- Weapon/grip connection.
- Secondary motion.
- Loop continuity.

Các checks phải có positive và negative fixtures.

Các thresholds cần được hiệu chỉnh theo style và action intent; không sử dụng một bộ luật cứng cho mọi loại sprite.

**Kết quả cần đạt:** QA có khả năng phát hiện các lỗi hình ảnh cụ thể mà agent trước đây bỏ sót.

## 2.5. P0 – Animation Planning và Motion Quality

### Hiện trạng

Workflow hiện có khả năng tạo frame từ master sprite bằng patch.

Animation principles đã có những hướng dẫn như anticipation, follow-through, overlap, silhouette và timing.

Nhưng tài liệu animation hiện tại cũng thừa nhận các kiểm tra còn blind trước limb arcs, self-occlusion qua torso, rotation và palette cycling.

### Bằng chứng thực tế

`Sword Slash`:
- Thanh kiếm thay đổi hướng nhưng torso gần như không tham gia.
- Chuyển động giữa vũ khí và cơ thể thiếu liên kết.
- Action không đủ thuyết phục.

`Claw Strike`:
- Các frame quá giống nhau.
- Chưa thể hiện rõ chuỗi chuẩn bị, tấn công và recovery.
- Có những vùng pixel gây nhiễu.

### Giải pháp

Hoàn thiện Choreography theo hướng pose-first.

Motion plan phải mô tả:

1. Neutral.
2. Anticipation.
3. Action preparation.
4. Acceleration.
5. Strike/Peak.
6. Impact.
7. Follow-through.
8. Recovery.

Từng part có role:

- Primary driver.
- Supporting.
- Counterbalance.
- Secondary lag.
- Pinned anchor.

Dùng existing rig hierarchy và joint relationships khi chúng thực sự tồn tại.

Giữ hybrid motion:

- Rigid translation.
- Ownership-aware localized discrete pixel poses.
- Controlled attachment movement.
- Deliberate whole-pixel placement.

Không mặc định dùng image rotation, interpolation hay warp.

Mỗi loại action phải có motion contract riêng. Không ép một cú đâm thẳng phải có arc hoặc một nhân vật stoic phải chuyển động torso nhiều.

**Kết quả cần đạt:** animation phải đọc được hành động, giữ anatomy và có chuyển động phối hợp.

## 2.6. P0 – Master Sprite Quality chưa được kiểm soát đủ chặt

### Hiện trạng

Nếu master sprite ban đầu có:
- Silhouette sai.
- Form yếu.
- Anatomy khó phân biệt.
- Pixel clusters nhiễu.
- Material thiếu rõ ràng.

thì animation kế thừa toàn bộ những nhược điểm đó.

### Giải pháp

Đưa Master Sprite Acceptance thành một gate bắt buộc trước animation.

Các bước:
1. Silhouette.
2. Proportion.
3. Anatomy.
4. Palette.
5. Material.
6. Shading.
7. Pixel clusters.
8. Native-resolution readability.

AI không được phép tự chuyển sang animation nếu master còn lỗi nghiêm trọng.

## 2.7. P1 – Repair chưa có đủ bằng chứng và giới hạn ảnh hưởng

### Hiện trạng

Patch workflow cho phép chỉnh sửa theo vùng và part, nhưng quy trình repair chưa đảm bảo đầy đủ rằng sửa một lỗi không phát sinh những thay đổi không mong muốn ở các vùng khác.

### Giải pháp

Xây dựng Evidence-based Repair.

Mỗi repair cần khai báo:
- Target frame.
- Target part.
- Target region.
- Expected changes.
- Allowed neighboring changes.
- Expected invariants.

Sau khi sửa:
- So sánh trước/sau.
- Kiểm tra mọi pixel ngoài vùng sửa.
- Kiểm tra ownership.
- Rebuild các frame bị ảnh hưởng.
- Chạy lại validation.
- Giữ lại evidence.

Phân biệt sửa độc lập với sửa có coupling được cho phép.

## 2.8. P1 – Reference Intelligence chưa trở thành năng lực sản xuất

### Hiện trạng

Pixelsmith có Visual Reference Index và task-based routing.

Tuy nhiên, việc truy xuất reference mới chỉ là một phần nhỏ của quy trình.

### Giải pháp

Reference Intelligence cần trả lời:

- Reference phù hợp với task nào?
- Nó thể hiện kỹ thuật gì?
- Phần nào có thể học?
- Phần nào xung đột với project constraints?
- Có áp dụng được vào palette và canvas hiện tại không?
- Có được phép sử dụng hoặc đóng gói reference không?

Học cách Pixelcore lựa chọn tài liệu theo tác vụ và học kiến thức từ Pixel Art Sprites.

Không chỉ tăng số lượng hình ảnh.

## 2.9. P1 – Asset Pipeline chưa hoàn thiện

### Hiện trạng

Pixelsmith đã có PNG, GIF, sprite sheet, metadata, layered PNG và manifest.

Nhưng việc bàn giao asset editable chuyên nghiệp vẫn còn giới hạn.

### Giải pháp

- Native Aseprite writer.
- Aseprite reader/import.
- Layered asset package.
- Animation tags.
- Frame duration preservation.
- Unity layered importer.
- Export verification.
- Reproducible asset builds.

Không thực hiện trước khi quality pipeline đạt mức chấp nhận.

## 2.10. P2 – Product Expansion chưa có workflow chuyên biệt

Hiện tại reference library đã đề cập UI, Background, Tilemap và VFX.

Nhưng reference tồn tại không có nghĩa là các năng lực sản xuất này đã hoàn thành.

Cần các workflow riêng:

- Tileset: grid, adjacency, edge continuity, autotiling.
- UI: hierarchy, state, spacing, readability.
- Background: composition, depth, lighting, parallax.
- VFX: shape, timing, brightness, particle motion.

Chỉ mở rộng khi core sprite workflow đã ổn định.

---

# 3. TARGET SYSTEM ARCHITECTURE

## 3.1. Kiến trúc tổng thể

Pixelsmith nên có các tầng sau:

### Layer 1 – Agent Interaction

AI Skill, prompt workflow, task routing và user interaction.

### Layer 2 – Visual Intelligence

Visual Planning, reference retrieval, art direction và design contract.

### Layer 3 – Structured Authoring

Grid, patch, palette, anatomy, parts, layers và choreography.

### Layer 4 – Rendering and Processing

Clean, render, composite, animation build, export.

### Layer 5 – Quality Intelligence

Pixel provenance, Pixel QA, Visual QA, Motion QA và evidence-based repair.

### Layer 6 – Delivery

PNG, GIF, sprite sheet, layered assets, Aseprite và game engine integrations.

### Layer 7 – Evaluation

Benchmark, human review, regression và competitive evaluation.

Các tầng phải có interfaces rõ ràng. Không tạo một module khổng lồ chứa mọi trách nhiệm.

## 3.2. Luồng xử lý mục tiêu

```text
USER BRIEF
    |
    v
VISUAL PLANNING
    |
    v
ART DIRECTION + DESIGN CONTRACT
    |
    v
REFERENCE INTELLIGENCE
    |
    v
MASTER SPRITE AUTHORING
    |
    v
MASTER SPRITE ACCEPTANCE
    |
    v
ANATOMY + PARTS + LAYERS
    |
    v
KEY-POSE / CHOREOGRAPHY PLANNING
    |
    v
ANIMATION AUTHORING
    |
    v
PIXEL QA + ANATOMY QA + MOTION QA
    |
    v
EVIDENCE-BASED REPAIR
    |
    v
HUMAN VISUAL REVIEW
    |
    v
ASSET DELIVERY
```

Nếu một gate thất bại, workflow phải quay lại đúng bước gây lỗi thay vì sửa toàn bộ sprite.

---

# 4. PROPOSED DEVELOPMENT WORK PACKAGES

# PART 0 – CURRENT ARCHITECTURE ASSESSMENT

**Priority: P0**

## Objective

Xác định chính xác repo hiện tại có những gì và thiết kế kiến trúc mục tiêu mà không làm mất các năng lực đang hoạt động tốt.

## Tasks

1. Map toàn bộ source modules.
2. Map CLI commands và dependencies.
3. Map data formats.
4. Map current animation workflow.
5. Map anatomy/layer workflow.
6. Kiểm tra test coverage.
7. Xác định duplicated responsibilities.
8. Đối chiếu những thiết kế Choreography đã được owner chấp nhận.
9. Phân loại capability theo tình trạng thực tế.

## Deliverables

- Current architecture map.
- Capability inventory.
- Technical debt list.
- Integration map.
- Missing capability list.
- Target architecture proposal.

## Acceptance

Mọi capability quan trọng phải có file/module evidence hoặc được đánh dấu rõ ràng là chưa implement.

---

# PART 1 – ART QUALITY STANDARD & BENCHMARK

**Priority: P0**

## Objective

Tạo tiêu chuẩn chất lượng độc lập để đánh giá hình ảnh trước khi cải tiến hệ thống.

## Tasks

### 1. Static Sprite Quality Standard

Định nghĩa:

- Silhouette readability.
- Shape language.
- Proportions.
- Anatomical separation.
- Pixel cluster discipline.
- Palette compliance.
- Value hierarchy.
- Material rendering.
- Lighting.
- Visual noise.

### 2. Animation Quality Standard

Định nghĩa:

- Key pose readability.
- Action phases.
- Timing.
- Spacing.
- Motion arcs.
- Joint continuity.
- Attachment.
- Anticipation.
- Follow-through.
- Overlap.
- Secondary motion.
- Loop continuity.

### 3. Pixel Defect Catalog

Mỗi loại lỗi phải gồm:

- Symptom.
- Example.
- Likely cause.
- Detection method.
- Repair method.
- False-positive cases.

### 4. Benchmark Pilot

Bắt đầu với 12 tác vụ:

- 4 static sprite tasks.
- 4 structured editing tasks.
- 4 animation tasks.

Mở rộng lên 30 tác vụ trong competitive evaluation.

### 5. Independent Evaluation

Tách:
- Automated scoring.
- Expert visual scoring.
- Owner acceptance.

## Deliverables

- `SPRITE_ART_QUALITY_STANDARD.md`
- `ANIMATION_QUALITY_STANDARD.md`
- `PIXEL_DEFECT_CATALOG.md`
- `QUALITY_BENCHMARK_SPEC.md`
- Benchmark pilot assets.

## Acceptance

Có task inputs cố định, rubric đóng băng trước đánh giá và output có thể tái kiểm tra.

Không sử dụng output của cùng agent làm ground truth.

---

# PART 2 – VISUAL PLANNING ENGINE

**Priority: P0**

## Objective

Biến yêu cầu bằng ngôn ngữ tự nhiên thành kế hoạch hình ảnh có cấu trúc, có liên hệ trực tiếp với quá trình authoring và QA.

## Proposed Components

### A. Visual Brief Expansion

Bổ sung các nội dung:
- Subject and role.
- Canvas and scale.
- Art direction.
- Visual hierarchy.
- Silhouette.
- Materials.
- Palette.
- Lighting.
- Anatomy.
- Motion intent.
- Constraints.

### B. Visual Decomposition

Áp dụng sáu nhóm khái niệm học từ Pixelcore:

- Plane.
- Shape.
- Form.
- Material.
- Light.
- Motion.

Bổ sung semantic game-art concepts:

- Character parts.
- Attachment relationships.
- Layering.
- Pixel cluster strategy.
- Gameplay readability.

### C. Design Contract

Visual Plan phải được chuyển thành những tiêu chí có thể đánh giá.

Ví dụ:

| Visual intent | QA relationship |
|---|---|
| Locked 10-color palette | Palette compliance |
| Clear claw silhouette | Silhouette review |
| Metal sword | Material and value grouping |
| Top-left lighting | Shading-direction check |
| Attached sword grip | Grip-contact validation |
| Controlled canopy motion | Off-action-quiet validation |

Không phải mọi ý đồ nghệ thuật đều có thể tự động đo lường. Những phần không thể kiểm tra cần được trình bày rõ trong human review.

### D. Plan-to-Authoring Integration

Kết nối với:
- Brief.
- Style.
- Grid.
- Anatomy.
- Layers.
- Choreography.
- QA configuration.

## Acceptance

AI Agent có thể tạo một visual plan có cấu trúc và hệ thống có thể sử dụng nó làm căn cứ cho authoring và QA.

---

# PART 3 – PIXEL PROVENANCE & VISUAL QA

**Priority: P0**

## Objective

Tạo khả năng truy xuất nguồn gốc pixel và chẩn đoán lỗi hình ảnh.

## A. Pixel Provenance

Thiết kế provenance representation chứa:

- Source identity.
- Source coordinate.
- Destination coordinate.
- Operation ID.
- Part identity.
- Ownership state.
- Layer identity.
- Visibility/compositing state.
- Provenance class.

Chỉ tạo chi tiết đầy đủ trong trace mode khi cần thiết.

## B. Pixel Integrity QA

Kiểm tra:

- Newly painted fragments.
- Disconnected components.
- Unintended one-pixel artifacts.
- Invalid ownership transfer.
- Unauthorized patch changes.
- Color/material inconsistency.
- Missing pixels.
- Alpha/compositing errors.

## C. Visual Structure QA

Kiểm tra:

- Silhouette.
- Shape proportions.
- Negative space.
- Anatomical separation.
- Pixel cluster patterns.
- Lighting direction.
- Material distinction.
- Local contrast.

## D. Motion-aware Diff

So sánh pixel dựa trên:
- Part-local coordinates.
- Provenance mapping.
- Actual movement data.
- Ownership.
- Layer visibility.

Phân biệt movement hợp lệ với pixel mới hoặc pixel bị mất.

## E. Fault Injection

Tạo các lỗi có chủ đích:

- Stray pixel.
- Wrong-part ownership.
- Disconnected component.
- Alpha issue.
- Layer order problem.
- Stationary region mutation.
- In-place recolor.
- Pixel deletion.
- Detached weapon.
- Incorrect joint relationship.

Mỗi detector phải có positive và negative tests.

## Acceptance

Bộ QA phát hiện được các lỗi đã định nghĩa với evidence rõ ràng, không dùng cách giảm threshold hoặc suppress warning để làm kết quả đẹp hơn.

---

# PART 4 – CHOREOGRAPHY & MOTION INTELLIGENCE

**Priority: P0**

## Objective

Hoàn thiện khả năng tạo animation nhiều anatomical parts có phối hợp và giữ được chất lượng pixel-art.

## A. Choreography Planning

Sử dụng beat × part/group motion plan.

Các thông tin cần có:
- Action intent.
- Motion phases.
- Primary driver.
- Supporting parts.
- Counterbalance.
- Secondary lag.
- Pinned anchors.
- End state.

Giữ schema V1 đã được thống nhất trong phạm vi tương thích hiện tại.

## B. Pose Planning

Tạo key poses trước khi tạo in-betweens.

Mỗi pose phải có:
- Silhouette.
- Part positions.
- Joint relationships.
- Attachment.
- Balance.
- Action readability.

Có thể sử dụng joint chain làm planning và constraint model. Không mặc định rằng mọi chuyển động phải được giải quyết bằng joint-angle rotation.

## C. Hybrid Motion

Cơ chế mặc định:
- Rigid translation.
- Localized discrete pixel poses.
- Ownership-aware editing.
- Controlled attachment.
- Whole-pixel movement.

Không sử dụng arbitrary interpolation, blurry transforms hoặc image warping làm phương pháp mặc định.

## D. Action Templates

Ban đầu hỗ trợ:
- Idle.
- Walk.
- Run.
- Sword slash.
- Thrust.
- Claw swipe.
- Hurt.
- Death.
- Custom.

Các templates là starting points, không phải frame counts hoặc motion formulas bắt buộc.

## E. Motion QA

Các nhóm checks:
- Pose distinctness.
- Joint continuity.
- Attachment.
- Weapon/grip connection.
- Motion trajectory.
- Action-phase readability.
- Timing.
- Spacing.
- Body participation.
- Secondary motion.
- Loop continuity.
- Static-region integrity.

Các checks phải dựa trên action intent; không áp dụng cứng cho mọi animation style.

## F. Initial Quality Remediation

Ba animation cần làm lại và nghiệm thu:

1. `idle_breathe`.
2. `sword_slash`.
3. `claw_strike`.

Phải phân biệt lỗi master sprite, segmentation, patch, rendering và motion planning trước khi sửa.

## Acceptance

Animation phải:
- Dễ đọc ở native resolution.
- Không có pixel bất thường chưa giải thích.
- Giữ anatomy và attachment.
- Có timing và spacing phù hợp.
- Thể hiện rõ action intent.
- Được owner đánh giá trực tiếp.

---

# PART 5 – EVIDENCE-BASED REPAIR & VISUAL REVIEW

**Priority: P0**

## Objective

Biến vòng xem, chẩn đoán và sửa artwork thành workflow có kiểm soát.

## A. Look Round Workflow

Học từ Pixelcore:
- Render.
- Review full image.
- Region crop.
- Measure.
- Diagnose.
- Generate NEXT action.
- Rebuild.
- Compare.
- Handover.

## B. Repair Scope Lock

Mỗi repair phải khai báo phạm vi:

- Frame.
- Part.
- Region.
- Target defect.
- Expected change.
- Permitted coupled changes.
- Invariants.

Kiểm tra mọi pixel ngoài phạm vi sửa.

## C. Review Interface

Phát triển HTML visual reviewer:

- GIF playback.
- Replay.
- Slow motion.
- Frame-by-frame.
- 1x/native.
- Nearest-neighbor zoom.
- Contact sheet.
- Diff sheet.
- Silhouette strip.
- Layer toggles.
- Part highlighting.
- Defect overlays.
- Provenance trace.
- Before/after comparison.
- Rating and notes.

## D. Owner Acceptance

Lưu kết quả vào acceptance record:

- Animation identity.
- Version of assets.
- Review date.
- Score.
- Accepted/rejected.
- Defect checklist.
- Owner notes.

Review pack không thay thế formal C2 evaluation.

## Acceptance

Owner có thể xem output trực tiếp, hiểu lỗi, đánh giá và đưa ra quyết định nghiệm thu.

---

# PART 6 – REFERENCE INTELLIGENCE & ART KNOWLEDGE

**Priority: P1**

## Objective

Biến reference library thành năng lực hỗ trợ tạo hình và kiểm tra.

## A. Reference Retrieval

Giữ task-based routing.

Bổ sung:
- Reference applicability.
- Style compatibility.
- Technical relevance.
- Project constraints.
- Licensing status.

## B. Visual Knowledge

Phát triển các nhóm kiến thức:

- Sprite design.
- Pixel clusters.
- Silhouette.
- Palette and hue shifting.
- Material rendering.
- Lighting.
- Animation.
- Tilesets.
- UI.
- Background.
- VFX.

## C. Knowledge-to-Capability

Mỗi phần kiến thức mới cần liên kết với ít nhất một trong:
- Authoring rule.
- QA check.
- Visual plan field.
- Repair method.
- Review criterion.

Không thêm tài liệu chỉ để tăng kích thước reference library.

## D. Competitor Learning

Pixelcore:
- Visual decomposition.
- Region inspection.
- Look rounds.
- Measurable visual checks.
- Deterministic rendering.
- Reference routing.

Pixel Art Sprites:
- Sharp edges.
- Pixel patterns.
- Palette.
- Shading.
- Animation fundamentals.
- Failure modes.

Không sao chép artwork, kiến trúc hoặc các quy tắc cứng không phù hợp.

## Acceptance

Reference Intelligence cải thiện quyết định của AI và tạo được tác động đo lường trên benchmark.

---

# PART 7 – PROFESSIONAL ASSET PIPELINE

**Priority: P1**

## Objective

Hoàn thiện khả năng bàn giao game assets có thể chỉnh sửa và tích hợp.

## A. Aseprite

- Native `.aseprite` writer.
- Aseprite reader/import.
- Layers.
- Frames.
- Frame durations.
- Tags.
- Indexed palettes.
- Editable cel structure.

## B. Unity

- Layered C# importer.
- Sprite slicing.
- PPU configuration.
- Pivot.
- Animation metadata.
- Multiple layers.
- Runtime integration.
- Import validation.

## C. Production Reliability

- Asset manifests.
- Input dependency closure.
- Reproducible builds.
- File integrity.
- Export verification.
- Backward compatibility.

## Acceptance

Các output mở được và chỉnh sửa được trong Aseprite; Unity có thể import đúng cấu trúc và tạo được asset sử dụng trong project thực tế.

---

# PART 8 – GAME ART EXPANSION & COMPETITIVE BENCHMARK

**Priority: P2**

## Objective

Mở rộng Pixelsmith sang nhiều nhóm tài nguyên game và chứng minh lợi thế cạnh tranh.

## A. Tileset Workflow

- Tile grid.
- Terrain transitions.
- Edge/corner pieces.
- Adjacency.
- Autotiling.
- Seam validation.

## B. UI Workflow

- Panels.
- Buttons and states.
- HUD.
- Inventory.
- Icons.
- Typography.
- Layout consistency.

## C. Background and Environment

- Foreground/midground/background.
- Plane separation.
- Depth.
- Lighting.
- Parallax.
- Composition.

## D. VFX Workflow

- Impact.
- Hit.
- Explosions.
- Energy.
- Magic.
- Particles.
- Timing and brightness.

## E. Competitive Benchmark

Thiết kế benchmark ít nhất 30 tác vụ:

| Track | Tasks |
|---|---:|
| Static sprite creation | 6 |
| Image cleanup/conversion | 6 |
| Structured editing | 6 |
| Animation | 6 |
| Production assets | 6 |
| Total | 30 |

Đánh giá:
- Visual quality.
- Pixel integrity.
- Palette.
- Editability.
- Anatomy.
- Animation.
- Export.
- Reproducibility.
- Workflow effort.

So sánh Pixelsmith và Pixelcore bằng cùng input, cùng model/version và cùng evaluation protocol.

Hai workflow không bắt buộc dùng cùng nội bộ kỹ thuật hoặc output format.

Tách:
1. Visual-only evaluation.
2. Structured editing evaluation.
3. Animation evaluation.
4. Production pipeline evaluation.

Sử dụng blind human evaluation; không tự chấm output của chính agent tạo ra.

## Acceptance

Chỉ tuyên bố Pixelsmith vượt trội ở những nhóm tác vụ có benchmark evidence hỗ trợ.

---

# 5. IMPLEMENTATION WAVES & DEPENDENCIES

Không nên triển khai tất cả Part cùng lúc.

| Wave | Nội dung | Kết quả chính |
|---|---|---|
| Wave 1 | Part 0 + Part 1 | Hiểu hệ thống và có tiêu chuẩn nghiệm thu |
| Wave 2 | Part 2 + Part 3 | Planning và QA có thể kiểm tra |
| Wave 3 | Part 4 + Part 5 | Animation tốt và repair có kiểm soát |
| Wave 4 | Part 6 | Reference thành năng lực sản xuất |
| Wave 5 | Part 7 | Asset production |
| Wave 6 | Part 8 | Expansion và competitive proof |

### Dependency rules

- Part 0 là đầu vào của mọi phần.
- Part 1 phải được hoàn thiện trước khi tuyên bố chất lượng của các phần tiếp theo.
- Part 2 cung cấp design intent cho Part 3 và Part 4.
- Part 3 cung cấp pixel-level diagnosis cho Part 5.
- Part 4 và Part 5 phải kết hợp để đạt animation acceptance.
- Part 6 hỗ trợ xuyên suốt, không được làm chậm P0.
- Part 7 phụ thuộc vào chất lượng output và manifest ổn định.
- Part 8 chỉ mở rộng sau khi core workflow đã được kiểm chứng.

Có thể thực hiện nghiên cứu Part 6 song song với các phần khác nếu không gây xung đột tài nguyên.

---

# 6. QUALITY GATES AND DEFINITION OF DONE

Mọi Part phải có acceptance criteria riêng.

## Gate A – Technical Correctness

- Source contracts đúng.
- Schema đúng.
- Deterministic behavior.
- Không phá backward compatibility.
- Tests có positive và negative fixtures.

## Gate B – Pixel Integrity

- Palette compliance.
- Pixel provenance.
- Ownership.
- No unexplained contamination.
- Layer compositing.
- Scoped repair correctness.

## Gate C – Visual Quality

- Silhouette.
- Proportions.
- Anatomy.
- Material.
- Pixel clusters.
- Shading.
- Readability.

## Gate D – Motion Quality

- Key pose readability.
- Joint continuity.
- Attachment.
- Timing.
- Spacing.
- Motion trajectory.
- Follow-through.
- Loop.

## Gate E – Production Readiness

- Editable output.
- Importability.
- Manifest.
- Reproducibility.
- Asset integrity.

## Gate F – Human Acceptance

Owner reviews actual static sprites and playable animations.

Một hệ thống không được tuyên bố artistic quality PASS chỉ dựa trên machine tests.

### Initial owner acceptance target

Ba animation ban đầu:

- `idle_breathe`.
- `sword_slash`.
- `claw_strike`.

Mỗi animation:
- At least 4/5 owner visual rating.
- Zero confirmed stray-pixel defects.
- No critical anatomy/attachment defect.
- Motion readable at native resolution.
- Owner explicitly accepts.

Các ngưỡng bổ sung phải được hiệu chỉnh thông qua pilot benchmark.

---

# 7. PROJECT GOVERNANCE AND AI IMPLEMENTATION METHOD

## 7.1. Plan-first implementation

Mỗi Part cần có implementation plan chi tiết trước khi code.

Kế hoạch con phải gồm:

- Problem statement.
- Current-state evidence.
- Proposed solution.
- Architecture.
- Files affected.
- Data contracts.
- Tests.
- Visual validation.
- Dependencies.
- Risks.
- Acceptance criteria.

Không được bắt đầu implementation khi mới có một mô tả ý tưởng chung.

## 7.2. Parallel work

AI Agents có thể đảm nhận các work package khác nhau.

Tuy nhiên:

- Mỗi work package phải có file ownership rõ ràng.
- Không để nhiều agent đồng thời sửa cùng một core module.
- Shared interfaces phải được xác định trước.
- Tích hợp sau khi từng nhóm có evidence.
- Một agent chịu trách nhiệm integration và regression review.

## 7.3. Implementation priorities

Thứ tự ưu tiên:

1. Chất lượng đầu ra.
2. Tính đúng đắn của dữ liệu và pixel.
3. Tính nhất quán animation.
4. Khả năng tái tạo và chỉnh sửa.
5. Khả năng mở rộng.
6. Tối ưu performance khi cần thiết.

Không hy sinh chất lượng để giảm lượng code hoặc token.

## 7.4. No false completion

Không chấp nhận các trường hợp:

- Test bị xóa để đạt PASS.
- Threshold bị nới lỏng không có bằng chứng.
- Artifact bị phân loại lại để che lỗi.
- Contact sheet được dùng thay cho live animation review.
- AI Agent tự phê duyệt artwork của chính nó.
- Documentation được đánh dấu complete dù feature chưa tồn tại.
- CLI thành công nhưng output không đạt yêu cầu.

---

# 8. MAIN PROJECT RISKS

| Risk | Impact | Mitigation |
|---|---|---|
| Visual Planning chỉ tạo thêm metadata | High | Buộc plan liên kết với authoring và QA |
| Pixel provenance sai | Critical | Positive/negative provenance fixtures |
| Motion checks quá cứng | High | Action-specific contracts và indeterminate verdicts |
| Automatic transforms làm hỏng pixel clusters | High | Preserve discrete pixel motion as default |
| QA quá nhiều false positives | High | Fault injection và clean-set measurement |
| QA bỏ lọt lỗi thật | Critical | Held-out mutants và human review |
| Reference library phình to | Medium | Task-scoped retrieval và knowledge-to-capability |
| Choreography hardcoded theo sample | High | Held-out rigs và actions |
| Repair ảnh hưởng part khác | High | Repair scope lock |
| Integration phức tạp | High | Modular interfaces và phased delivery |
| Product expansion quá sớm | High | Gate by core-quality acceptance |
| AI Agent tự đánh giá sai | Critical | Independent visual acceptance |

---

# 9. REQUIRED MASTER DELIVERABLES

Tài liệu tổng thể cần tạo:

1. `PIXELSMITH_MASTER_PRODUCT_IMPROVEMENT_PLAN.md`
2. `PIXELSMITH_CURRENT_ARCHITECTURE_ASSESSMENT.md`
3. `PIXELSMITH_CURRENT_PROBLEM_ANALYSIS.md`
4. `PIXELSMITH_TARGET_ARCHITECTURE.md`
5. `PIXELSMITH_COMPETITIVE_LEARNING_MATRIX.md`
6. `PIXELSMITH_ART_QUALITY_STANDARD.md`
7. `PIXELSMITH_ANIMATION_QUALITY_STANDARD.md`
8. `PIXELSMITH_QUALITY_BENCHMARK_SPEC.md`
9. `PIXELSMITH_DEVELOPMENT_WAVES.md`
10. `PIXELSMITH_RISK_AND_DEPENDENCY_REGISTER.md`

Mỗi Part 1–8 phải có implementation plan riêng.

Các file evidence, diagrams và sample assets được bổ sung khi thực sự cần thiết.

---

# 10. FINAL PRODUCT SUCCESS CRITERIA

Kế hoạch được coi là thành công khi Pixelsmith chứng minh được năm năng lực:

### 1. Create

Tạo được sprite đẹp, dễ nhận diện, tuân thủ visual brief và project art direction.

### 2. Edit

Chỉnh sửa đúng vùng, đúng part, giữ được các phần không liên quan.

### 3. Validate

Phát hiện, giải thích và xác định phạm vi của lỗi pixel và visual structure.

### 4. Animate

Tạo animation có motion rõ ràng, anatomy đúng, timing tốt và pixel consistency.

### 5. Deliver

Bàn giao asset có thể chỉnh sửa, tái sử dụng và tích hợp vào game.

Thành công không được đo bằng số lượng command, module, test hoặc tài liệu được tạo ra.

Thành công phải được đo bằng chất lượng asset đầu ra, khả năng chỉnh sửa chính xác, độ tin cậy của workflow và kết quả đánh giá độc lập.

---

# 11. OWNER REVIEW STATUS

This document is a master product proposal.

No implementation is authorized by this document alone.

After independent review, each Part must have its detailed implementation plan and acceptance criteria finalized.

The owner will authorize implementation after reviewing the complete master plan and its subplans.

**Final strategic direction: Build Pixelsmith into a high-quality, controllable, verifiable and production-ready game-art system. Learn from Pixelcore's planning and visual review, learn from pixel-art fundamentals, preserve Pixelsmith's structured pixel-editing advantage, and prove quality through real artwork rather than software metrics.**