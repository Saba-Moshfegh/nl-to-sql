CREATE TABLE customers (
    id SERIAL PRIMARY KEY,
    company_name TEXT NOT NULL,
    contact_name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    created_at TIMESTAMP NOT NULL
);

CREATE TABLE products (
    id SERIAL PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    unit_price NUMERIC(10, 2) NOT NULL
);

CREATE TABLE orders (
    id SERIAL PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES customers(id),
    status TEXT NOT NULL,
    ordered_at TIMESTAMP NOT NULL
);

CREATE TABLE order_items (
    id SERIAL PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES orders(id),
    product_id INTEGER NOT NULL REFERENCES products(id),
    quantity INTEGER NOT NULL,
    unit_price NUMERIC(10, 2) NOT NULL
);

INSERT INTO customers (company_name, contact_name, email, created_at) VALUES
    ('Northwind Labs', 'Ava Reed', 'ava@northwindlabs.example', '2026-01-03 09:15:00'),
    ('Summit Retail', 'Noah Patel', 'noah@summitretail.example', '2026-01-12 14:20:00'),
    ('Harbor Health', 'Mia Chen', 'mia@harborhealth.example', '2026-02-05 11:05:00'),
    ('Bright Office', 'Liam Walker', 'liam@brightoffice.example', '2026-02-18 16:30:00'),
    ('Maple Foods', 'Sophia Kim', 'sophia@maplefoods.example', '2026-03-01 10:10:00'),
    ('Canyon Supply', 'Ethan Brooks', 'ethan@canyonsupply.example', '2026-03-14 13:45:00'),
    ('Bluebird Travel', 'Olivia Diaz', 'olivia@bluebirdtravel.example', '2026-03-29 08:55:00'),
    ('Riverstone Media', 'Lucas Green', 'lucas@riverstonemedia.example', '2026-04-02 15:05:00');

INSERT INTO products (name, category, unit_price) VALUES
    ('Starter Subscription', 'software', 49.00),
    ('Professional Subscription', 'software', 99.00),
    ('Analytics Add-On', 'software', 29.00),
    ('Onboarding Package', 'service', 250.00),
    ('Priority Support', 'service', 120.00);

INSERT INTO orders (customer_id, status, ordered_at) VALUES
    (1, 'paid', '2026-03-03 10:00:00'),
    (2, 'paid', '2026-03-15 13:10:00'),
    (3, 'pending', '2026-03-20 09:25:00'),
    (4, 'paid', '2026-03-21 17:40:00'),
    (5, 'cancelled', '2026-03-28 12:05:00'),
    (6, 'paid', '2026-04-01 08:30:00'),
    (7, 'pending', '2026-04-04 11:50:00'),
    (8, 'paid', '2026-04-06 14:15:00');

INSERT INTO order_items (order_id, product_id, quantity, unit_price) VALUES
    (1, 1, 2, 49.00),
    (1, 4, 1, 250.00),
    (2, 2, 1, 99.00),
    (2, 5, 1, 120.00),
    (3, 1, 3, 49.00),
    (3, 3, 1, 29.00),
    (4, 2, 2, 99.00),
    (4, 3, 2, 29.00),
    (5, 4, 1, 250.00),
    (6, 2, 1, 99.00),
    (6, 5, 1, 120.00),
    (7, 1, 1, 49.00),
    (7, 3, 1, 29.00),
    (8, 2, 3, 99.00),
    (8, 4, 1, 250.00);

CREATE ROLE agent_reader LOGIN PASSWORD 'agent_reader';

GRANT CONNECT ON DATABASE agentic_ai_demo TO agent_reader;
GRANT USAGE ON SCHEMA public TO agent_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO agent_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO agent_reader;
