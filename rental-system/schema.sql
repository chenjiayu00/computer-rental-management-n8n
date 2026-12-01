CREATE TABLE IF NOT EXISTS installation (
    id TINYINT PRIMARY KEY CHECK (id = 1),
    schema_version INT NOT NULL
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS users (
    id INT AUTO_INCREMENT PRIMARY KEY,
    username VARCHAR(64) NOT NULL UNIQUE,
    display_name VARCHAR(64) NOT NULL,
    role VARCHAR(24) NOT NULL,
    password_hash VARCHAR(255) NULL,
    mysql_login BOOLEAN NOT NULL DEFAULT FALSE,
    active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS asset_models (
    id INT AUTO_INCREMENT PRIMARY KEY,
    code VARCHAR(32) NOT NULL UNIQUE,
    name VARCHAR(100) NOT NULL,
    brand VARCHAR(48) NOT NULL,
    form_factor VARCHAR(32) NOT NULL,
    cpu VARCHAR(80) NOT NULL,
    memory_gb SMALLINT UNSIGNED NOT NULL,
    storage_gb SMALLINT UNSIGNED NOT NULL,
    display_spec VARCHAR(80) NOT NULL,
    monthly_rent DECIMAL(12,2) NOT NULL CHECK (monthly_rent > 0),
    deposit DECIMAL(12,2) NOT NULL CHECK (deposit >= 0),
    active BOOLEAN NOT NULL DEFAULT TRUE
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS assets (
    id INT AUTO_INCREMENT PRIMARY KEY,
    model_id INT NOT NULL,
    asset_code VARCHAR(40) NOT NULL UNIQUE,
    sn VARCHAR(80) NOT NULL UNIQUE,
    status ENUM('available','reserved','rented','inspection','repair','scrap_review','scrapped') NOT NULL DEFAULT 'available',
    needs_wipe BOOLEAN NOT NULL DEFAULT FALSE,
    location VARCHAR(100) NOT NULL,
    notes VARCHAR(500) NOT NULL DEFAULT '',
    received_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    KEY idx_asset_availability (model_id, status),
    CONSTRAINT fk_assets_model FOREIGN KEY (model_id) REFERENCES asset_models(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS customers (
    id INT AUTO_INCREMENT PRIMARY KEY,
    name VARCHAR(100) NOT NULL,
    kind ENUM('company','individual') NOT NULL DEFAULT 'company',
    contact VARCHAR(60) NOT NULL,
    phone VARCHAR(32) NOT NULL DEFAULT '',
    address VARCHAR(180) NOT NULL DEFAULT '',
    notes VARCHAR(500) NOT NULL DEFAULT '',
    active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS orders (
    id INT AUTO_INCREMENT PRIMARY KEY,
    customer_id INT NOT NULL,
    status ENUM('review','delivery','renting','returning','completed','cancelled') NOT NULL DEFAULT 'review',
    months SMALLINT UNSIGNED NOT NULL CHECK (months > 0),
    planned_start DATE NOT NULL,
    start_on DATE NULL,
    due_on DATE NULL,
    monthly_rent DECIMAL(12,2) NOT NULL,
    contract_rent DECIMAL(12,2) NOT NULL,
    deposit DECIMAL(12,2) NOT NULL,
    note VARCHAR(500) NOT NULL DEFAULT '',
    review_note VARCHAR(500) NOT NULL DEFAULT '',
    cancel_note VARCHAR(500) NOT NULL DEFAULT '',
    shipping_note VARCHAR(500) NOT NULL DEFAULT '',
    receiver VARCHAR(60) NOT NULL DEFAULT '',
    signature_note VARCHAR(500) NOT NULL DEFAULT '',
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    approved_at DATETIME NULL,
    shipped_at DATETIME NULL,
    signed_at DATETIME NULL,
    completed_at DATETIME NULL,
    KEY idx_order_due (status, due_on),
    CONSTRAINT fk_orders_customer FOREIGN KEY (customer_id) REFERENCES customers(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS order_items (
    id INT AUTO_INCREMENT PRIMARY KEY,
    order_id INT NOT NULL,
    model_id INT NOT NULL,
    model_name VARCHAR(148) NOT NULL,
    quantity SMALLINT UNSIGNED NOT NULL CHECK (quantity > 0),
    monthly_rent DECIMAL(12,2) NOT NULL CHECK (monthly_rent > 0),
    deposit DECIMAL(12,2) NOT NULL CHECK (deposit >= 0),
    UNIQUE KEY uq_order_line (order_id, model_id),
    CONSTRAINT fk_order_items_order FOREIGN KEY (order_id) REFERENCES orders(id),
    CONSTRAINT fk_order_items_model FOREIGN KEY (model_id) REFERENCES asset_models(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS allocations (
    id INT AUTO_INCREMENT PRIMARY KEY,
    item_id INT NOT NULL,
    asset_id INT NOT NULL,
    status ENUM('reserved','shipped','rented','received','returned','released') NOT NULL DEFAULT 'reserved',
    active_asset_id INT GENERATED ALWAYS AS (
        CASE WHEN status IN ('reserved','shipped','rented','received') THEN asset_id END
    ) STORED,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_allocated_asset (active_asset_id),
    CONSTRAINT fk_allocations_item FOREIGN KEY (item_id) REFERENCES order_items(id),
    CONSTRAINT fk_allocations_asset FOREIGN KEY (asset_id) REFERENCES assets(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS renewals (
    id INT AUTO_INCREMENT PRIMARY KEY,
    order_id INT NOT NULL,
    months SMALLINT UNSIGNED NOT NULL CHECK (months > 0),
    previous_due DATE NOT NULL,
    new_due DATE NOT NULL,
    rent DECIMAL(12,2) NOT NULL,
    note VARCHAR(500) NOT NULL DEFAULT '',
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_renewals_order FOREIGN KEY (order_id) REFERENCES orders(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS return_cases (
    id INT AUTO_INCREMENT PRIMARY KEY,
    order_id INT NOT NULL UNIQUE,
    status ENUM('requested','received','inspected','settled') NOT NULL DEFAULT 'requested',
    request_note VARCHAR(500) NOT NULL,
    received_note VARCHAR(500) NOT NULL DEFAULT '',
    settle_note VARCHAR(500) NOT NULL DEFAULT '',
    rent_due DECIMAL(12,2) NULL,
    inspection_fee DECIMAL(12,2) NULL,
    repair_fee DECIMAL(12,2) NULL,
    other_fee DECIMAL(12,2) NULL,
    deposit_received DECIMAL(12,2) NULL,
    refund_due DECIMAL(12,2) NULL,
    extra_due DECIMAL(12,2) NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    received_at DATETIME NULL,
    inspected_at DATETIME NULL,
    settled_at DATETIME NULL,
    CONSTRAINT fk_return_order FOREIGN KEY (order_id) REFERENCES orders(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS inspections (
    id INT AUTO_INCREMENT PRIMARY KEY,
    return_id INT NOT NULL,
    allocation_id INT NOT NULL UNIQUE,
    appearance ENUM('good','damaged') NOT NULL,
    hardware ENUM('good','fault') NOT NULL,
    accessories ENUM('complete','missing') NOT NULL,
    wiped BOOLEAN NOT NULL,
    outcome ENUM('available','repair','scrap_review') NOT NULL,
    fee DECIMAL(12,2) NOT NULL CHECK (fee >= 0),
    note VARCHAR(500) NOT NULL DEFAULT '',
    CONSTRAINT fk_inspections_return FOREIGN KEY (return_id) REFERENCES return_cases(id),
    CONSTRAINT fk_inspections_allocation FOREIGN KEY (allocation_id) REFERENCES allocations(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS tickets (
    id INT AUTO_INCREMENT PRIMARY KEY,
    asset_id INT NOT NULL,
    order_id INT NULL,
    customer_id INT NULL,
    mode ENUM('remote','shop') NOT NULL,
    status ENUM('pending','assigned','working','confirm','completed','cancelled') NOT NULL DEFAULT 'pending',
    open_asset_id INT GENERATED ALWAYS AS (
        CASE WHEN status IN ('pending','assigned','working','confirm') THEN asset_id END
    ) STORED,
    previous_asset_status VARCHAR(20) NULL,
    description VARCHAR(1000) NOT NULL,
    technician VARCHAR(64) NOT NULL DEFAULT '',
    diagnosis VARCHAR(1000) NOT NULL DEFAULT '',
    solution VARCHAR(1000) NOT NULL DEFAULT '',
    parts VARCHAR(500) NOT NULL DEFAULT '',
    result VARCHAR(1000) NOT NULL DEFAULT '',
    cost DECIMAL(12,2) NOT NULL DEFAULT 0 CHECK (cost >= 0),
    billable BOOLEAN NOT NULL DEFAULT FALSE,
    wiped BOOLEAN NOT NULL DEFAULT FALSE,
    outcome ENUM('fixed','irreparable') NULL,
    feedback VARCHAR(500) NOT NULL DEFAULT '',
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    closed_at DATETIME NULL,
    UNIQUE KEY uq_open_ticket (open_asset_id),
    CONSTRAINT fk_tickets_asset FOREIGN KEY (asset_id) REFERENCES assets(id),
    CONSTRAINT fk_tickets_order FOREIGN KEY (order_id) REFERENCES orders(id),
    CONSTRAINT fk_tickets_customer FOREIGN KEY (customer_id) REFERENCES customers(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS bills (
    id INT AUTO_INCREMENT PRIMARY KEY,
    order_id INT NOT NULL,
    kind ENUM('rent','deposit','extra','refund') NOT NULL,
    amount DECIMAL(12,2) NOT NULL CHECK (amount > 0),
    paid DECIMAL(12,2) NOT NULL DEFAULT 0 CHECK (paid >= 0),
    closed BOOLEAN NOT NULL DEFAULT FALSE,
    due_on DATE NOT NULL,
    note VARCHAR(200) NOT NULL,
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT ck_bill_paid CHECK (paid <= amount),
    CONSTRAINT fk_bills_order FOREIGN KEY (order_id) REFERENCES orders(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS payments (
    id INT AUTO_INCREMENT PRIMARY KEY,
    bill_id INT NOT NULL,
    user_id INT NOT NULL,
    amount DECIMAL(12,2) NOT NULL CHECK (amount > 0),
    method ENUM('bank','cash','offline') NOT NULL,
    note VARCHAR(500) NOT NULL DEFAULT '',
    paid_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    KEY idx_payment_date (paid_at),
    CONSTRAINT fk_payments_bill FOREIGN KEY (bill_id) REFERENCES bills(id),
    CONSTRAINT fk_payments_user FOREIGN KEY (user_id) REFERENCES users(id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS audit_logs (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    user_id INT NOT NULL,
    action VARCHAR(64) NOT NULL,
    subject VARCHAR(32) NOT NULL,
    record_id INT NOT NULL,
    detail VARCHAR(500) NOT NULL DEFAULT '',
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_audit_user FOREIGN KEY (user_id) REFERENCES users(id)
) ENGINE=InnoDB;
