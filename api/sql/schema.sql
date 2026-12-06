-- FashionVistar database schema (MySQL 8 / MariaDB 10.6+).
--
-- Safe to run more than once: every statement is CREATE TABLE IF NOT EXISTS,
-- so it will not touch tables that already exist on Hostinger.
--
-- No foreign keys on purpose: the live database has older tables with other
-- column types (e.g. users.id BIGINT UNSIGNED), and MySQL refuses foreign keys
-- whose column types or collations differ. Indexes keep lookups fast.
--
--   mysql -h HOST -u USER -p DB_NAME < sql/schema.sql

SET NAMES utf8mb4;

-- ------------------------------------------------------------
-- Catalog
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS brands (
    brand_id     INT AUTO_INCREMENT PRIMARY KEY,
    name         VARCHAR(150) NOT NULL,
    slug         VARCHAR(160) NOT NULL UNIQUE,
    logo_url     VARCHAR(1024) NULL,
    is_active    TINYINT(1) NOT NULL DEFAULT 1,
    created_at   TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Categories form a tree: "men" -> "men-shirts". Filtering products by a
-- parent slug (e.g. ?category=men) also returns products of its children.
CREATE TABLE IF NOT EXISTS categories (
    category_id         INT AUTO_INCREMENT PRIMARY KEY,
    name                VARCHAR(150) NOT NULL,
    slug                VARCHAR(160) NOT NULL UNIQUE,
    parent_category_id  INT NULL,
    is_active           TINYINT(1) NOT NULL DEFAULT 1,
    sort_order          INT NOT NULL DEFAULT 0,
    created_at          TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS products (
    id                INT AUTO_INCREMENT PRIMARY KEY,
    product_id        VARCHAR(64) NOT NULL UNIQUE,
    name              VARCHAR(255) NOT NULL,
    product_type      VARCHAR(100) NULL,
    brand_id          INT NOT NULL,
    category_id       INT NULL,
    price             DECIMAL(10,2) NOT NULL,
    mrp               DECIMAL(10,2) NULL,
    discount_percent  DECIMAL(5,2) NULL,
    rating            DECIMAL(3,2) NULL,
    rating_count      INT NOT NULL DEFAULT 0,
    in_stock          TINYINT(1) NOT NULL DEFAULT 1,
    is_sponsored      TINYINT(1) NOT NULL DEFAULT 0,
    tryon_supported   TINYINT(1) NOT NULL DEFAULT 0,
    is_active         TINYINT(1) NOT NULL DEFAULT 1,
    sort_order        INT NOT NULL DEFAULT 0,
    product_url       VARCHAR(1024) NULL,
    scraped_at        DATETIME NULL,
    created_at        TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at        TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    KEY idx_products_brand (brand_id),
    KEY idx_products_category (category_id),
    KEY idx_products_price (price)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Optional extra information shown on the product page. Every column may be empty.
CREATE TABLE IF NOT EXISTS product_details (
    product_id     VARCHAR(64) NOT NULL PRIMARY KEY,
    description    TEXT NULL,
    fit            VARCHAR(255) NULL,
    fabric         VARCHAR(255) NULL,
    pattern        VARCHAR(255) NULL,
    sustainable    VARCHAR(255) NULL,
    material_care  TEXT NULL,
    updated_at     TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- image_url is either absolute (https://...) or a path under the API's
-- /media folder (e.g. "products/men/shirt1.jpg"); the API turns relative
-- paths into absolute URLs in its responses.
CREATE TABLE IF NOT EXISTS products_image (
    id          INT AUTO_INCREMENT PRIMARY KEY,
    product_id  VARCHAR(64) NOT NULL,
    image_url   VARCHAR(1024) NOT NULL,
    is_primary  TINYINT(1) NOT NULL DEFAULT 0,
    sort_order  INT NOT NULL DEFAULT 0,
    KEY idx_products_image_product (product_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS products_size (
    id          INT AUTO_INCREMENT PRIMARY KEY,
    product_id  VARCHAR(64) NOT NULL,
    size        VARCHAR(32) NOT NULL,
    sort_order  INT NOT NULL DEFAULT 0,
    UNIQUE KEY uq_products_size (product_id, size)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS products_link (
    id               INT AUTO_INCREMENT PRIMARY KEY,
    product_id       VARCHAR(64) NOT NULL,
    affiliated_link  VARCHAR(2048) NOT NULL,
    created_at       TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    KEY idx_products_link_product (product_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS product_clicks (
    id          BIGINT AUTO_INCREMENT PRIMARY KEY,
    product_id  VARCHAR(64) NOT NULL,
    user_id     INT NULL,
    clicked_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    KEY idx_product_clicks_product (product_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Default people shown in the try-on preview before a user uploads a photo.
CREATE TABLE IF NOT EXISTS tryon_models (
    id          INT AUTO_INCREMENT PRIMARY KEY,
    gender      ENUM('men', 'women') NOT NULL,
    name        VARCHAR(100) NOT NULL,
    image_url   VARCHAR(1024) NOT NULL,
    is_default  TINYINT(1) NOT NULL DEFAULT 0,
    is_active   TINYINT(1) NOT NULL DEFAULT 1,
    UNIQUE KEY uq_tryon_models_image (image_url(255))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ------------------------------------------------------------
-- Users & auth
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS users (
    id          INT AUTO_INCREMENT PRIMARY KEY,
    name        VARCHAR(150) NULL,
    email       VARCHAR(255) NULL UNIQUE,
    phone       VARCHAR(32) NULL,
    avatar_url  VARCHAR(1024) NULL,
    created_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS auth_identities (
    id                INT AUTO_INCREMENT PRIMARY KEY,
    user_id           INT NOT NULL,
    provider          ENUM('email', 'google', 'facebook', 'phone') NOT NULL,
    provider_user_id  VARCHAR(255) NOT NULL,
    credential_hash   VARCHAR(255) NULL,
    created_at        TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_auth_identity (provider, provider_user_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS refresh_tokens (
    id          INT AUTO_INCREMENT PRIMARY KEY,
    user_id     INT NOT NULL,
    token_hash  CHAR(64) NOT NULL UNIQUE,
    expires_at  DATETIME NOT NULL,
    revoked_at  DATETIME NULL,
    created_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS otp_verifications (
    id           INT AUTO_INCREMENT PRIMARY KEY,
    phone        VARCHAR(32) NOT NULL,
    otp_hash     CHAR(64) NOT NULL,
    purpose      VARCHAR(32) NOT NULL,
    attempts     INT NOT NULL DEFAULT 0,
    expires_at   DATETIME NOT NULL,
    verified_at  DATETIME NULL,
    created_at   TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    KEY idx_otp_phone (phone)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;


-- ------------------------------------------------------------
-- Try-on usage (customer capture + daily fast try-on allowance)
-- ------------------------------------------------------------
-- One row per user per day: how many fast (third-party API) try-ons were used.
CREATE TABLE IF NOT EXISTS tryon_usage (
    user_id     BIGINT NOT NULL,
    usage_date  DATE NOT NULL,
    fast_used   INT NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, usage_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Every try-on a signed-in customer makes, whichever engine made it.
CREATE TABLE IF NOT EXISTS tryon_log (
    id          INT AUTO_INCREMENT PRIMARY KEY,
    user_id     BIGINT NOT NULL,
    product_id  VARCHAR(64) NULL,
    provider    VARCHAR(20) NOT NULL,
    status      VARCHAR(20) NOT NULL,
    detail      VARCHAR(255) NULL,
    created_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    KEY idx_tryon_log_user (user_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Customers who tapped "Get Pro" (no payments yet).
CREATE TABLE IF NOT EXISTS pro_interest (
    user_id     BIGINT NOT NULL PRIMARY KEY,
    created_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
