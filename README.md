# Quy Trình Sinh Dữ Liệu Giả Lập Đa Nguồn (Synthetic Cross-Source Generator)

Tài liệu này mô tả chi tiết quy trình sinh dữ liệu giả lập từng bước (Step-by-Step), cách thức ánh xạ các tệp tài liệu tham chiếu (Reference Data), logic nghiệp vụ ghép nối (Matching), **các công thức ràng buộc toán học** và danh sách các tệp dữ liệu đầu ra (Output Deliverables).

Hiện tại, quy trình tập trung vào 2 nguồn dữ liệu chính: **Viễn thông (Telecom)** và **Bảo hiểm Xã hội (BHXH)** (kèm nguồn Đăng ký phương tiện giao thông).

---

## BƯỚC 1: CẤU HÌNH THAM SỐ ĐẦU VÀO (`CONFIG`)

Tất cả các biến điều khiển được cấu hình tập trung tại **Cell 01** trong Notebook [notebooks/generate.ipynb](file:///notebooks/generate.ipynb), phân tách rõ ràng giữa biến yêu cầu mục tiêu và biến logic nghiệp vụ:

### 1.1. Nhóm biến yêu cầu mục tiêu (`TARGET_CONFIG`)
Quy định quy mô và tỷ lệ giao thoa bài toán mong muốn:
* `total_persons`: Tổng số con người định danh gốc trong dân số (Person Master). Mặc định: **10.000**.
* `bhxh_coverage_rate`: Tỷ lệ dân số tham gia BHXH (VD: `0.70` $\rightarrow$ 7.000 người).
* `telecom_coverage_rate`: Tỷ lệ dân số có thuê bao viễn thông (VD: `0.46` $\rightarrow$ 4.600 người).
* `vehicle_owner_rate`: Tỷ lệ dân số đứng tên đăng ký xe (VD: `0.25`).
* `bhxh_telecom_overlap_rate`: **Tỷ lệ người xuất hiện đồng thời trên cả BHXH và Viễn thông** (VD: `0.30` $\rightarrow$ 3.000 người trùng khớp).
* `bhxh_vehicle_overlap_rate`: Tỷ lệ người có cả BHXH và đứng tên xe.

> [!IMPORTANT]
> ###  CÔNG THỨC RÀNG BUỘC TOÁN HỌC VỀ TỶ LỆ TRÙNG KHỚP (NGUYÊN LÝ TẬP HỢP VENN)
> Để không xảy ra lỗi phân bổ (`ValueError: Sample larger than population or is negative`), số người trùng giữa BHXH và Telecom ($N_{BT}$) tính trên tổng dân số $N$ **bắt buộc phải thỏa mãn đồng thời cả 2 cận**:
> 
> $$\max(0, N_B + N_T - N) \le N_{BT} \le \min(N_B, N_T)$$
> 
> **Quy đổi theo tỷ lệ (Coverage Rate):**
> $$\max(0.0, \text{Rate}_B + \text{Rate}_T - 1.0) \le \text{Rate}_{\text{Overlap}} \le \min(\text{Rate}_B, \text{Rate}_T)$$
> 
> *Nếu cấu hình vi phạm cận dưới ($\text{Rate}_B + \text{Rate}_T - \text{Rate}_{\text{Overlap}} > 1.0$), tập người không có BHXH sẽ không đủ số lượng để bù đắp cho nhóm chỉ có SIM Telecom, dẫn đến lỗi toán học.*


---

### 1.2. Nhóm biến logic nghiệp vụ (`LOGIC_CONFIG`)
* **Tỷ lệ sở hữu SIM:** Khách hàng có thể sở hữu 1, 2 hoặc 3 SIM theo trọng số thực tế:
  * 1 SIM: **75%** | 2 SIM: **20%** | 3 SIM: **5%**
* **Gói cước viễn thông:** Trả trước (`PRE_BASIC`, `PRE_DATA`, `PRE_COMBO`), Trả sau (`POST_BASIC`, `POST_DATA`, `POST_COMBO`).
* **Lương BHXH:** 5.000.000 đến 30.000.000 VNĐ.
* **Tỷ lệ chuyển việc (đa kỳ BHXH):** 15% người có 2 giai đoạn công tác khác nhau.
* **Căn cước công dân (CCCD):** Cấp trong giai đoạn `2021-01-01` đến `2025-12-31`.

### 1.3. Nhóm biến hệ thống (`SYSTEM_CONFIG`)
* `seed = 42`: Cố định bộ sinh ngẫu nhiên để đảm bảo tính tái lập 100%.
* `write_csv = True`: Xuất kết quả ra các file CSV chuẩn.

---

## BƯỚC 2: CÁC TÀI LIỆU VÀ DANH MỤC THAM CHIẾU (`data/reference/`)

Trước khi sinh dữ liệu, hệ thống nạp các bộ danh mục thực tế của Việt Nam vào bộ nhớ (tại **Cell 02 & Cell 03**):

| Tệp tham chiếu (Reference File) | Nội dung dữ liệu | Mục đích sử dụng |
|:---|:---|:---|
| `names/boy.txt`, `girl.txt` | Hơn 2.500 tên nam và nữ phổ biến của người Việt | Ghép với danh sách họ (Nguyễn, Trần, Lê...) để tạo họ và tên tự nhiên |
| `ethnicities/vietnam_ethnicities_reference.json` | 54 dân tộc Việt Nam (Kinh, Tày, Thái, Mường...) | Phân bổ dân tộc (85% Kinh, 15% dân tộc thiểu số) |
| `province_code/tinh_tp.json` | 63 mã tỉnh/thành phố lịch sử (001 Hà Nội, 079 TP.HCM...) | Dùng để sinh 3 chữ số đầu tiên của số thẻ CCCD 12 số |
| `place_of_origin/province.json` & `ward.json` | Danh mục 34 tỉnh/thành mới và 3.321 xã/phường | Sinh địa chỉ cư trú hành chính chuẩn xác |
| `phone/vietnam_mobile_prefixes.json` | 36 đầu số di động chuẩn (Viettel, Vina, Mobi, Vietnamobile...) | Sinh số điện thoại 10 số theo đúng chuẩn ITU-T E.164 |
| `jobs/bls_jobs_vietnam.json` | 328 chức danh nghề nghiệp chuẩn hóa quốc tế (bản dịch VN) | Gán nghề nghiệp cho người dân |
| `jobs/VNR500_2025_theo_71_nganh_nghe.json` | Top 500 doanh nghiệp lớn nhất Việt Nam thuộc 71 ngành kinh tế | Gán tên công ty và mã số thuế doanh nghiệp (10 số) cho người đóng BHXH |
| `hospitals/benh_vien_34_tinh_thanh.json` | 205 bệnh viện tiếp nhận KCB BHYT tại 34 tỉnh/thành phố | Gán nơi đăng ký khám chữa bệnh ban đầu khớp với tỉnh thường trú |

---

## BƯỚC 3: SINH DỮ LIỆU CON NGƯỜI GỐC (GROUND TRUTH PERSON MASTER)

Hệ thống sinh danh sách dân số độc lập làm gốc (tại **Cell 03** của notebook). Mỗi con người được sinh theo các quy tắc:

1. **Họ và tên:** Chọn ngẫu nhiên Họ trong 16 họ phổ biến nhất Việt Nam + Tên đệm và tên từ `boy.txt` hoặc `girl.txt` theo giới tính.
2. **Ngày sinh & Tuổi:** Năm sinh ngẫu nhiên từ 1950 đến 2005 (độ tuổi lao động và trưởng thành từ 21 đến 76 tuổi).
3. **Số thẻ CCCD (12 chữ số):** Xây dựng theo đúng cấu trúc quy định của Bộ Công an:
   $$\text{CCCD} = \underbrace{\text{Mã tỉnh lịch sử}}_{\text{3 số}} + \underbrace{\text{Thế kỷ \& Giới tính}}_{\text{1 số}} + \underbrace{\text{Năm sinh}}_{\text{2 số}} + \underbrace{\text{Số ngẫu nhiên}}_{\text{6 số}}$$
   * *Mã tỉnh:* Lấy ngẫu nhiên từ `province_code/tinh_tp.json` (VD: `001` - Hà Nội, `079` - TP.HCM).
   * *Mã thế kỷ/giới tính:* Thế kỷ 20 (Nam: 0, Nữ: 1); Thế kỷ 21 (Nam: 2, Nữ: 3).
4. **Ngày cấp & Ngày hết hạn thẻ CCCD (Luật Căn cước 2023):**
   * Ngày cấp: Ngẫu nhiên trong giai đoạn cấp đổi CCCD gắn chip `2021-01-01` đến `2025-12-31`.
   * Ngày hết hạn: Tính chuẩn theo Điều 21 Luật Căn cước tại các mốc **14, 25, 40 và 60 tuổi**. Người được cấp thẻ từ 60 tuổi trở lên sẽ có giá trị **vô thời hạn** (`NaT`). Có xử lý trường hợp sinh ngày 29/02 năm nhuận.
5. **Số điện thoại & Email định danh:**
   * SĐT: Chọn đầu số nhà mạng từ `vietnam_mobile_prefixes.json` + 7 chữ số ngẫu nhiên.
   * Email: Chuẩn hóa không dấu từ họ tên và năm sinh (VD: `an.nguyen1995@gmail.com`).
6. **Nơi cư trú:** Bốc ngẫu nhiên một xã/phường từ `ward.json` và liên kết với tỉnh/thành tương ứng từ `province.json`.

---

## BƯỚC 4: PHÂN BỔ THAM GIA NGUỒN DỮ LIỆU (SOURCE MEMBERSHIP)

Tại **Cell 04**, hệ thống phân bổ các cá thể vào từng nguồn dữ liệu theo nguyên lý tập hợp Venn:

```
                      TỔNG DÂN SỐ: N NGƯỜI (10.000)
┌───────────────────────────────────┬───────────────────────────────────┐
│         BHXH (7.000 người)        │       NGOÀI BHXH (3.000 người)    │
│                                   │                                   │
│  ┌──────────────┬──────────────┐  │  ┌──────────────┬──────────────┐  │
│  │  Chỉ có BHXH │  GIAO NHAU   │  │  │ Chỉ có Telecom│ Ngoài cả hai │  │
│  │  (4.000 ng)  │  (3.000 ng)  │  │  │  (1.600 ng)   │  (1.400 ng)  │  │
│  │              │  BHXH ∩ TEL  │  │  │              │              │  │
│  └──────────────┴──────────────┘  │  └──────────────┴──────────────┘  │
│                 ▲                                                     │
│                 └────────── Thuê bao Telecom: 4.600 người ────────────┘
```

### 4.1. Quy trình chọn người:
* **Bước 4.1:** Chọn ngẫu nhiên $N_B = \text{round}(N \times \text{bhxh\_coverage\_rate})$ người có BHXH.
* **Bước 4.2:** Trong $N_B$ người có BHXH, bốc ra đúng $N_{BT} = \text{round}(N \times \text{bhxh\_telecom\_overlap\_rate})$ người để đưa vào tập Viễn thông.
* **Bước 4.3:** Bốc thêm $N_T - N_{BT}$ người từ nhóm **không có BHXH** (`non_bhxh`) để hoàn tất tập Viễn thông.

### 4.2. Phân tích chi tiết lỗi `Sample larger than population or is negative`:
Khi chạy lệnh:
```python
membership_rng.sample(non_bhxh, n_telecom - n_bt)
```
* Số người cần lấy từ nhóm không có BHXH là $k = N_T - N_{BT}$.
* Tổng số người không có BHXH có sẵn trong dân số là $\text{len}(non\_bhxh) = N - N_B$.
* **Nếu $k > \text{len}(non\_bhxh)$**, tức là:
  $$N_T - N_{BT} > N - N_B \iff N_B + N_T - N_{BT} > N \iff \text{Rate}_B + \text{Rate}_T - \text{Rate}_{\text{Overlap}} > 1.0$$
  Hệ thống sẽ bị thiếu người để bốc, gây ra lỗi `ValueError: Sample larger than population`.

> **Ví dụ mâu thuẫn điển hình:** Dân số 10.000 người, BHXH 87% (8.700 người), Telecom 77% (7.700 người), muốn Overlap 30% (3.000 người):
> * Cần lấy $7.700 - 3.000 = 4.700$ người không có BHXH.
> * Nhưng toàn bộ dân số chỉ còn $10.000 - 8.700 = 1.300$ người không có BHXH!
> * $4.700 > 1.300 \rightarrow$ Báo lỗi ngay lập tức.
> * Với BHXH 87% và Telecom 77%, tỷ lệ trùng tối thiểu bắt buộc là: $8.700 + 7.700 - 10.000 = 6.400$ người ($64\%$).

### 4.3. Ràng buộc đối với nguồn Đăng ký xe (Vehicle Registration):
Số người vừa có BHXH vừa đứng tên xe ($N_{BV}$) không thể vượt quá tổng số chủ xe ($N_V$):
$$N_{BV} \le \min(N_B, N_V) \quad \text{với } N_V \le \text{total\_vehicles}$$
Nếu `total_vehicles = 300`, số chủ xe tối đa là 300 người, do đó $N_{BV}$ tối đa chỉ là 300 người.

---

## BƯỚC 5: SINH DỮ LIỆU NGUỒN VIỄN THÔNG (`src_telecom_customers.csv`)

Tại **Cell 06**, hệ thống duyệt qua $N_T$ khách hàng viễn thông để sinh dữ liệu Source:

1. **Mô phỏng Đa SIM (Multi-SIM):**
   * Áp dụng trọng số: 75% 1 SIM, 20% 2 SIM, 5% 3 SIM.
   * Trung bình 1 khách hàng sở hữu $\approx 1.30$ SIM.
2. **Sinh thông tin kỹ thuật mạng:**
   * Nhà mạng viễn thông (`telco_operator`): Tự động ánh xạ 100% từ 3 số đầu của SĐT (`msisdn`) theo danh mục nhà mạng Việt Nam (Viettel, VinaPhone, MobiFone, Vietnamobile, Gmobile, MVNO).
   * Mã khách hàng: `CUSTxxxxxx` (dùng chung cho các SIM của cùng 1 người).
   * Mã hợp đồng: `CTRxxxxxx` riêng cho từng SIM.
   * Mã thuê bao: `SUBxxxxxx`.
   * Số Serial SIM (ICCID): Chuỗi 19–20 số bắt đầu bằng `8984` (mã ITU-T E.118 Việt Nam).
   * Số IMSI: Chuỗi 15 số bắt đầu bằng `452` (MCC Việt Nam).
   * Ngày kích hoạt SIM (`sim_activated_at`): Kiểu Date từ `2024-01-01` đến nay.
   * Gói cước: Gán ngẫu nhiên gói Trả trước hoặc Trả sau.
3. **Kế thừa thông tin định danh:**
   * Lấy số điện thoại, họ tên, ngày sinh, giới tính, số CCCD, ngày cấp CCCD, nơi cấp CCCD, ngày hết hạn CCCD, địa chỉ thường trú, nghề nghiệp từ Person Master.
4. **Kết quả đầu ra:** Bảng gồm đúng **22 cột dữ liệu** (bao gồm trường nhà mạng `telco_operator`).

---

## BƯỚC 6: SINH DỮ LIỆU NGUỒN BẢO HIỂM XÃ HỘI (`src_social_insurance.csv`)

Tại **Cell 07**, hệ thống duyệt qua $N_B$ người tham gia BHXH để sinh dữ liệu:

1. **Mô phỏng Đa kỳ đóng (Chuyển việc):**
   * 85% người có 1 kỳ đóng liên tục.
   * 15% người có 2 kỳ đóng (chuyển đơn vị công tác).
   * Trung bình 1 người có $\approx 1.15$ kỳ đóng.
2. **Ánh xạ Cơ sở khám chữa bệnh ban đầu (KCB BHYT):**
   * Tra cứu tỉnh thường trú của công dân trong tệp `hospitals/benh_vien_34_tinh_thanh.json`.
   * Chọn một bệnh viện thuộc đúng tỉnh đó $\rightarrow$ Lấy tên bệnh viện (`initial_care_facility`) và mã cơ sở (`medical_facility_code` gồm 2 số mã tỉnh + 3 số thứ tự viện).
3. **Ánh xạ Cơ quan BHXH quản lý:**
   * Gán chuẩn theo cú pháp: `"Cơ quan BHXH tỉnh {residence_province}"`.
4. **Ánh xạ Nghề nghiệp với Doanh nghiệp & Bệnh viện (Matching Rules):**
   * Tra cứu chức danh nghề nghiệp của công dân trong tệp `jobs/employer_occupation_rules.json`:
     * **Nếu là nghề Core ngành:** Chỉ gán đơn vị thuộc nhóm ngành đó trong 705 doanh nghiệp & bệnh viện (500 doanh nghiệp VNR500 + 205 bệnh viện toàn quốc thuộc 72 nhóm ngành; VD: Bác sĩ, Điều dưỡng $\rightarrow$ Bệnh viện; Phi công $\rightarrow$ Vietjet Air; Dược sĩ $\rightarrow$ Công ty Dược / Bệnh viện; Lập trình viên $\rightarrow$ Công ty Viễn thông / FPT).
     * **Nếu là nghề Common Support:** Gán ngẫu nhiên trong toàn bộ 705 doanh nghiệp và bệnh viện (VD: Kế toán, Nhân sự, Pháp chế, IT quản trị văn phòng).
     * **Nếu có 2 kỳ đóng:** Ưu tiên đổi sang doanh nghiệp/bệnh viện khác ở kỳ thứ 2.
   * Lấy tên doanh nghiệp (`employer_name`) và mã số thuế 10 số (`employer_tax_token`).
5. **Mã số sổ BHXH & Mã BHYT:** Gán bằng chính 12 số thẻ CCCD của công dân.
6. **Mức lương đóng BHXH:** Chọn ngẫu nhiên từ 5.000.000 đến 30.000.000 VNĐ.
7. **Kết quả đầu ra:** Bảng gồm đúng **20 cột dữ liệu** (đã bỏ trường `insurance_end_date`).

---

## BƯỚC 7: ĐỐI SOÁT LIÊN KẾT CHÉO (CROSS-SOURCE MATCHING)

Hệ thống thiết lập tệp chân lý phục vụ đánh giá thuật toán Matching:

1. **Cơ sở ghép nối:** $N_{BT}$ con người nằm trong tập giao thoa $BHXH \cap Telecom$.
2. **Quan hệ $M:N$ (Record Expansion):**
   * Vì 1 người có thể có 2 kỳ BHXH và sở hữu từ 1 đến 3 SIM, nên 1 cá thể có thể tạo ra nhiều cặp bản ghi trùng khớp giữa bảng BHXH và bảng Viễn thông.
   * Công thức:
     $$\text{Tổng cặp Matches} = \sum_{p \in \text{Overlap}} (\text{Số kỳ BHXH}_p \times \text{Số SIM}_p)$$
3. **Kết quả thực tế:** Với cấu hình 10.000 dân số và 3.000 người giao thoa ($30\%$), hệ thống tạo ra **3.893 cặp liên kết thực thể** được ghi nhận vào tệp `gt_identity_matches.csv`.

---

## BƯỚC 8: DANH SÁCH TỆP ĐẦU RA (OUTPUT DELIVERABLES)

Khi chạy đến cell cuối cùng, hệ thống tự động xuất các tệp dữ liệu vào thư mục `output/`:

### 8.1. Các tệp dữ liệu nguồn (Source Data - Cung cấp cho thuật toán Matching)
* **`output/sources/src_telecom_customers.csv`**
  * Quy mô mẫu (15.000 dân): **~9.700 dòng, 22 cột**.
  * Ý nghĩa: Dữ liệu hồ sơ khách hàng, thuê bao và thông tin nhà mạng từ các nhà mạng viễn thông.
* **`output/sources/src_social_insurance.csv`**
  * Quy mô mẫu (15.000 dân): **~12.600 dòng, 20 cột**.
  * Ý nghĩa: Dữ liệu quá trình đóng bảo hiểm xã hội và BHYT từ cơ quan BHXH.

### 8.2. Các tệp dữ liệu chân lý (Ground Truth - Chỉ dùng để đánh giá kết quả)
* **`output/ground_truth/gt_person_master.csv`**
  * Quy mô mẫu: **10.000 dòng, 17 cột**.
  * Ý nghĩa: Danh mục con người gốc với đầy đủ thuộc tính định danh cá nhân độc lập.
* **`output/ground_truth/gt_source_membership.csv`**
  * Quy mô mẫu: **10.000 dòng, 4 cột** (`person_id`, `has_bhxh`, `has_telecom`, `has_vehicle`).
  * Ý nghĩa: Ghi nhận trạng thái tham gia từng nguồn của mỗi cá thể.
* **`output/ground_truth/gt_identity_matches.csv`**
  * Quy mô mẫu: **~3.900 dòng, 6 cột** (`person_id`, `national_id`, `insurance_record_id`, `subscription_id`, `phone_number`, `full_name`).
  * Ý nghĩa: Bảng đáp án chân lý (Ground Truth Labels) để tính toán **Precision, Recall, F1-Score** cho các mô hình Record Linkage / Entity Resolution.