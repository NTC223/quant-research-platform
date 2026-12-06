ALTER TABLE research.help_categories
    ADD COLUMN IF NOT EXISTS parent_id BIGINT REFERENCES research.help_categories(id);
