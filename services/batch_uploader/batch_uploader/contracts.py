"""Verified operational CSV contracts for Telecom and Vehicle Registration batch publication."""

from __future__ import annotations

from dataclasses import dataclass

FORBIDDEN_GROUND_TRUTH_COLUMNS = frozenset(
    {
        "person_id",
        "vehicle_id",
        "registered_owner_person_id",
        "trip_id",
        "insurance_record_id",
        "source_row_index",
    }
)


@dataclass(frozen=True)
class DatasetContract:
    """Authoritative source CSV filename and exact ordered columns for one batch dataset."""

    dataset: str
    filename: str
    expected_columns: tuple[str, ...]

    @property
    def column_count(self) -> int:
        return len(self.expected_columns)


TELECOM_CONTRACT = DatasetContract(
    dataset="telecom",
    filename="src_telecom_customers.csv",
    expected_columns=(
        "msisdn",
        "telco_operator",
        "identity_document_number",
        "document_issue_date",
        "document_issue_place",
        "document_expiry_date",
        "residence_address",
        "customer_id",
        "full_name",
        "date_of_birth",
        "gender",
        "nationality",
        "contract_id",
        "sub_id",
        "email",
        "sim_serial",
        "imsi",
        "plan_code",
        "sim_activated_at",
        "plan_type",
        "interests",
        "occupation",
        "billing_address",
        "residence_commune",
        "residence_province",
        "residence_commune_old",
        "residence_district_old",
        "residence_province_old",
        "residence_commune_new",
        "residence_province_new",
        "residence_address_old",
        "residence_address_new",
    ),
)

VEHICLE_CONTRACT = DatasetContract(
    dataset="vehicle",
    filename="src_vehicle_registrations.csv",
    expected_columns=(
        "plate_number",
        "plate_color",
        "vehicle_color",
        "owner_document_number",
        "owner_document_issue_date",
        "owner_document_issue_place",
        "registered_owner_name",
        "registered_owner_dob",
        "registered_owner_gender",
        "plate_registration_date",
        "registration_fee_payment_place",
        "owner_address",
        "residence_commune_old",
        "residence_district_old",
        "residence_province_old",
        "residence_commune_new",
        "residence_province_new",
        "residence_address_old",
        "residence_address_new",
        "created_at",
        "source_updated_at",
        "contact_phone",
        "contact_email",
        "vehicle_type",
        "manufacture_year",
        "vehicle_model",
        "vin_token",
        "engine_token",
    ),
)

DATASET_CONTRACTS: dict[str, DatasetContract] = {
    "telecom": TELECOM_CONTRACT,
    "vehicle": VEHICLE_CONTRACT,
}
