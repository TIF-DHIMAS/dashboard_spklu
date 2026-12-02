
import pandas as pd
import numpy as np
import json
import requests
from io import StringIO

URL_DATA = 'https://docs.google.com/spreadsheets/d/e/2PACX-1vQpro3esJDAdEsGRc-UbAtwqsUony4zn4jb6xtuAfAdEaJjtGLCkZMa75qMzi5-pnUdv3uiGfusHr_t/pub?gid=312487335&single=true&output=csv'
URL_MATRIKS = 'https://docs.google.com/spreadsheets/d/e/2PACX-1vQpro3esJDAdEsGRc-UbAtwqsUony4zn4jb6xtuAfAdEaJjtGLCkZMa75qMzi5-pnUdv3uiGfusHr_t/pub?gid=1780305250&single=true&output=csv'

# ================= PENGATURAN =================
Q_HIGH = 0.80
Q_LOW = 0.20

ALPHA = 0.60
BETA = 0.40


# ================= FETCH DATA =================
def fetch_csv(url):
    res = requests.get(url, timeout=60)
    res.raise_for_status()

    if "html" in res.text[:500].lower():
        raise Exception("Gagal mengambil CSV")

    return pd.read_csv(StringIO(res.text))


# ================= MATCHING SCORE =================
def hitung_skor(donor_df, rec_row):

    df_temp = donor_df.copy()

    # Selisih kapasitas
    df_temp['SELISIH_CAP'] = abs(
        df_temp['KAPASITAS'] - rec_row['KAPASITAS']
    )

    max_cap = df_temp['SELISIH_CAP'].max()

    df_temp['NORM_CAP'] = (
        df_temp['SELISIH_CAP'] / max_cap
        if max_cap > 0 else 0
    )

    # Selisih skor TOPSIS
    df_temp['SELISIH_SCORE'] = abs(
        df_temp['SCORE'] - rec_row['SCORE']
    )

    max_score = df_temp['SELISIH_SCORE'].max()

    df_temp['NORM_SCORE'] = (
        df_temp['SELISIH_SCORE'] / max_score
        if max_score > 0 else 0
    )

    # Skor pencocokan
    df_temp['SKOR_AKHIR'] = (
        ALPHA * df_temp['NORM_CAP']
        + BETA * df_temp['NORM_SCORE']
    )

    return df_temp.sort_values(
        'SKOR_AKHIR', ascending=True
    )


# ================= KLASIFIKASI REKOMENDASI =================
def klasifikasi_rekomendasi(df):

    # Kuantil transaksi dihitung dari SPKLU yang
    # mempunyai transaksi positif.
    transaksi_aktif = df.loc[
        df['RATA2TRANSAKSI'] > 0,
        'RATA2TRANSAKSI'
    ]

    if transaksi_aktif.empty:
        q_transaksi_low = 0
        q_transaksi_high = 0
    else:
        q_transaksi_low = transaksi_aktif.quantile(Q_LOW)
        q_transaksi_high = transaksi_aktif.quantile(Q_HIGH)

    q_score_low = df['SCORE'].quantile(Q_LOW)
    q_score_high = df['SCORE'].quantile(Q_HIGH)

    def rekom(row):

        transaksi = row['RATA2TRANSAKSI']
        skor = row['SCORE']

        # 1. Transaksi nol
        if transaksi <= 0:
            return "EVALUASI PEMANFAATAN"

        # 2. Transaksi tinggi dan skor tinggi
        elif (
            transaksi >= q_transaksi_high
            and skor >= q_score_high
        ):
            return "TAMBAH UNIT"

        # 3. Transaksi rendah dan skor rendah
        elif (
            transaksi <= q_transaksi_low
            and skor <= q_score_low
        ):
            return "POTENSI RELOKASI"

        # 4. Kondisi lainnya
        else:
            return "OPTIMAL"

    df['REKOMENDASI'] = df.apply(rekom, axis=1)

    batas = {
        "transaksi_q20": float(q_transaksi_low),
        "transaksi_q80": float(q_transaksi_high),
        "score_q20": float(q_score_low),
        "score_q80": float(q_score_high)
    }

    return df, batas


# ================= MAIN =================
def main():

    try:
        print("START")

        # ================= AHP =================
        df_m = fetch_csv(URL_MATRIKS)

        df_m = df_m.set_index(
            df_m.columns[0]
        ).astype(str)

        for col in df_m.columns:
            df_m[col] = df_m[col].str.replace(
                ',', '.', regex=False
            )

        df_m = df_m.apply(
            pd.to_numeric, errors='coerce'
        )

        if df_m.isna().any().any():
            raise Exception("Matriks AHP mengandung nilai kosong")

        matrix = df_m.values

        if matrix.shape[0] != matrix.shape[1]:
            raise Exception("Matriks AHP harus persegi")

        if np.any(matrix.sum(axis=0) == 0):
            raise Exception("Jumlah kolom matriks AHP adalah nol")

        weights = (
            matrix / matrix.sum(axis=0)
        ).mean(axis=1)

        n = len(matrix)

        lambda_max = np.mean(
            np.dot(matrix, weights) / weights
        )

        ci = (lambda_max - n) / (n - 1)

        RI = {
            1: 0,
            2: 0,
            3: 0.58,
            4: 0.90,
            5: 1.12,
            6: 1.24,
            7: 1.32,
            8: 1.41,
            9: 1.45,
            10: 1.49
        }

        if n not in RI:
            raise Exception("Nilai RI belum tersedia")

        cr = ci / RI[n] if RI[n] > 0 else 0

        if cr >= 0.1:
            raise Exception(
                "Consistency Ratio tidak konsisten"
            )

        # ================= BACA DATA SPKLU =================
        df = fetch_csv(URL_DATA)

        df.columns = df.columns.str.strip()

        mapping = {
            'RATA2TRANSAKSI': 'Transaksi',
            'KBLBB': 'Pengguna EV',
            'KAPASITAS': 'Kapasitas',
            'BIAYA': 'Biaya',
            'UMUR': 'Umur'
        }

        keys = list(mapping.keys())

        wajib = keys + [
            'UP3',
            'ID_SPKLU',
            'Nama Stasiun'
        ]

        hilang = [
            col for col in wajib
            if col not in df.columns
        ]

        if hilang:
            raise Exception(
                "Kolom tidak ditemukan: " + str(hilang)
            )

        for col in keys:
            df[col] = pd.to_numeric(
                df[col].astype(str).str.replace(
                    ',', '.', regex=False
                ),
                errors='coerce'
            ).fillna(0)

        df['RATA2TRANSAKSI'] = (
            df['RATA2TRANSAKSI'].clip(lower=0)
        )

        df['KAPASITAS'] = (
            df['KAPASITAS'].clip(lower=0)
        )

        if len(weights) != len(keys):
            raise Exception(
                "Jumlah bobot AHP tidak sama dengan jumlah kriteria"
            )

        # ================= TOPSIS =================
        mat = df[keys].values.astype(float)

        pembagi = np.sqrt(
            (mat ** 2).sum(axis=0)
        )

        pembagi[pembagi == 0] = 1

        norm = mat / pembagi

        weighted = norm * weights

        # Benefit: Transaksi, Pengguna EV, Kapasitas
        # Cost: Biaya, Umur
        benefit_idx = [0, 1, 2]

        ideal_pos = np.zeros(weighted.shape[1])
        ideal_neg = np.zeros(weighted.shape[1])

        for i in range(weighted.shape[1]):

            if i in benefit_idx:
                ideal_pos[i] = weighted[:, i].max()
                ideal_neg[i] = weighted[:, i].min()

            else:
                ideal_pos[i] = weighted[:, i].min()
                ideal_neg[i] = weighted[:, i].max()

        d_pos = np.sqrt(
            ((weighted - ideal_pos) ** 2).sum(axis=1)
        )

        d_neg = np.sqrt(
            ((weighted - ideal_neg) ** 2).sum(axis=1)
        )

        penyebut = d_pos + d_neg

        df['SCORE'] = np.divide(
            d_neg,
            penyebut,
            out=np.zeros_like(d_neg),
            where=penyebut != 0
        )

        # ================= KLASIFIKASI =================
        df, batas_kuantil = klasifikasi_rekomendasi(df)

        df['REKOMENDASI_DETAIL'] = df['REKOMENDASI']

        df['PENGGANTI_LOKASI'] = "-"

        # ================= PENERIMA =================
        penerima = df[
            df['REKOMENDASI'] == 'TAMBAH UNIT'
        ].copy()

        # ================= DAFTAR DONOR =================
        donor_optimal = df[
            df['REKOMENDASI'] == 'OPTIMAL'
        ].copy()

        donor_relokasi = df[
            df['REKOMENDASI'] == 'POTENSI RELOKASI'
        ].copy()

        used_donor = set()

        # ================= MATCHING DONOR =================
        for i, rec in penerima.iterrows():

            kandidat = None
            sumber_donor = None

            # PRIORITAS 1:
            # OPTIMAL pada UP3 yang sama
            donor_same_optimal = donor_optimal[
                (donor_optimal['UP3'] == rec['UP3'])
                & (~donor_optimal.index.isin(used_donor))
            ]

            # PRIORITAS 2:
            # OPTIMAL pada UP3 lain
            donor_other_optimal = donor_optimal[
                (donor_optimal['UP3'] != rec['UP3'])
                & (~donor_optimal.index.isin(used_donor))
            ]

            # PRIORITAS 3:
            # RELOKASI pada UP3 yang sama
            donor_same_relo = donor_relokasi[
                (donor_relokasi['UP3'] == rec['UP3'])
                & (~donor_relokasi.index.isin(used_donor))
            ]

            # PRIORITAS 4:
            # RELOKASI pada UP3 lain
            donor_other_relo = donor_relokasi[
                (donor_relokasi['UP3'] != rec['UP3'])
                & (~donor_relokasi.index.isin(used_donor))
            ]

            tahapan = [
                ("OPTIMAL-UP3-SAMA", donor_same_optimal),
                ("OPTIMAL-UP3-LAIN", donor_other_optimal),
                ("RELOKASI-UP3-SAMA", donor_same_relo),
                ("RELOKASI-UP3-LAIN", donor_other_relo)
            ]

            # Cari donor berdasarkan urutan prioritas.
            for nama, calon in tahapan:

                if not calon.empty:

                    kandidat = hitung_skor(
                        calon, rec
                    )

                    sumber_donor = nama
                    break

            # Jika tidak ada donor
            if kandidat is None or kandidat.empty:

                df.loc[i, 'REKOMENDASI_DETAIL'] = (
                    "TAMBAH UNIT (Tanpa donor tersedia)"
                )

                continue

            # Ambil donor terbaik
            best = kandidat.iloc[0]

            used_donor.add(best.name)

            # Catat pada penerima
            df.loc[i, 'REKOMENDASI_DETAIL'] = (
                f"TAMBAH UNIT (Dari: "
                f"{best['ID_SPKLU']} - "
                f"{best['Nama Stasiun']}, "
                f"{best['KAPASITAS']} kW)"
            )

            # Catat pada donor
            if sumber_donor.startswith("OPTIMAL"):
                label_donor = "OPTIMAL"
            else:
                label_donor = "POTENSI RELOKASI"

            df.loc[best.name, 'REKOMENDASI_DETAIL'] = (
                f"{label_donor} (DIGUNAKAN SEBAGAI DONOR) "
                f"-> Ke: {rec['ID_SPKLU']} - "
                f"{rec['Nama Stasiun']}"
            )

            # ================= PENGGANTI LOKASI =================
            if label_donor == "POTENSI RELOKASI":

                kandidat_pengganti = df[
                    (df['UP3'] == best['UP3'])
                    & (df.index != best.name)
                    & (
                        df['REKOMENDASI']
                        == 'POTENSI RELOKASI'
                    )
                    & (~df.index.isin(used_donor))
                ]

                if not kandidat_pengganti.empty:

                    pengganti = kandidat_pengganti.sort_values(
                        'SCORE',
                        ascending=False
                    ).iloc[0]

                    df.loc[
                        best.name,
                        'PENGGANTI_LOKASI'
                    ] = (
                        f"Pengganti di wilayah: "
                        f"{pengganti['ID_SPKLU']} - "
                        f"{pengganti['Nama Stasiun']}"
                    )

                else:

                    df.loc[
                        best.name,
                        'PENGGANTI_LOKASI'
                    ] = (
                        "Tidak ada pengganti di wilayah yang sama"
                    )

        # ================= URUTKAN HASIL =================
        df = df.sort_values(
            by='SCORE',
            ascending=False
        )

        # ================= SIMPAN HASIL =================
        ahp_output = {

            "cr": round(float(cr), 6),

            "lambda_max": round(float(lambda_max), 6),

            "ci": round(float(ci), 6),

            "is_consistent": bool(cr < 0.1),

            "weights": {
                mapping[k]: round(float(w), 6)
                for k, w in zip(keys, weights)
            },

            "metode_klasifikasi": (
                "Transaksi nol = Evaluasi Pemanfaatan; "
                "Transaksi tinggi dan SCORE tinggi = Tambah Unit; "
                "Transaksi rendah dan SCORE rendah = Potensi Relokasi; "
                "lainnya = Optimal."
            ),

            "batas_kuantil": batas_kuantil,

            "prioritas_donor": [
                "OPTIMAL - UP3 sama",
                "OPTIMAL - UP3 lain",
                "POTENSI RELOKASI - UP3 sama",
                "POTENSI RELOKASI - UP3 lain"
            ],

            "keterangan_donor": (
                "Setiap donor hanya digunakan satu kali. "
                "EVALUASI PEMANFAATAN tidak otomatis menjadi donor."
            )
        }

        with open(
            'ahp_results.json',
            'w',
            encoding='utf-8'
        ) as f:

            json.dump(
                ahp_output,
                f,
                indent=4,
                ensure_ascii=False
            )

        df.to_json(
            'data_spklu.json',
            orient='records',
            indent=4,
            force_ascii=False
        )

        print("SUCCESS")
        print("Batas kuantil:", batas_kuantil)
        print("Jumlah penerima:", len(penerima))
        print("Jumlah donor terpakai:", len(used_donor))

    except Exception as e:

        print("ERROR:", e)

        with open(
            'ahp_results.json',
            'w',
            encoding='utf-8'
        ) as f:

            json.dump(
                {"error": str(e)},
                f,
                indent=4
            )

        with open(
            'data_spklu.json',
            'w',
            encoding='utf-8'
        ) as f:

            json.dump([], f)


if __name__ == "__main__":
    main()
