SET search_path TO community, research, pool, auth, public;

INSERT INTO help_categories (slug, name, description, sort_order) VALUES
    ('wq-challenge-country', 'WQ Challenge Country', NULL, 1),
    ('general-faqs', 'General FAQs', NULL, 3),
    ('research-faqs', 'Research FAQs', NULL, 4),
    ('getting-started-for-users', 'Getting Started for Users', NULL, 5)
ON CONFLICT (slug) DO NOTHING;


INSERT INTO help_articles (
    category_id, slug, title, body, author_label, helpful_count, total_feedback_count,
    read_minutes, published_at, is_promoted, sort_order
)
SELECT c.id, v.slug, v.title, v.body, v.author_label, v.helpful_count, v.total_feedback_count,
       v.read_minutes, v.published_at, v.is_promoted, v.sort_order
FROM help_categories c
JOIN (VALUES
    ('what-is-challenge-country-leaderboard', 'What is Challenge-Country Leaderboard?',
     'Challenge-Country leaderboard is Stage 2 of the WQ Challenge. Your alphas are ranked on a daily leaderboard against other users in your country. Top-ranked users are selected for the WorldQuant consultant program invitation.',
     'NL41370', 45, 45, 1, TIMESTAMPTZ '2026-07-24 00:00:00+00', TRUE, 1),
    ('does-my-historical-activity-count-toward-my-ranking', 'Does my historical activity count toward my ranking?',
     'Yes, however, ongoing submissions matter more than a single burst of activity.',
     'NL41370', 7, 7, 1, TIMESTAMPTZ '2026-07-24 00:00:00+00', FALSE, 2),
    ('how-do-i-improve-my-ranking', 'How do I improve my ranking?',
     E'Focus on all three components:\n\n- **IS Performance:** Build higher-quality alphas that perform well.\n- **Uniqueness:** Diversify your alpha ideas — explore different datasets, regions, and approaches rather than submitting variations of the same alpha.\n- **Submission Days:** Submit consistently. Regular daily activity is weighted positively.',
     'NL41370', 17, 17, 1, TIMESTAMPTZ '2026-07-24 00:00:00+00', FALSE, 3),
    ('how-does-challenge-country-lead-to-a-consultant-role', 'How does Challenge-Country lead to a consultant role?',
     'Users who rank in the top portion of their country''s leaderboard are invited to take a written exam. Users who pass the exam potentially receive an invitation to the WorldQuant consultant program.',
     'NL41370', 15, 15, 1, TIMESTAMPTZ '2026-07-24 00:00:00+00', FALSE, 4),
    ('can-i-see-where-other-countries-rank', 'Can I see where other countries rank?',
     'No. You can only see your own country''s leaderboard. Rankings are country-scoped.',
     'NL41370', 6, 6, 1, TIMESTAMPTZ '2026-07-24 00:00:00+00', FALSE, 5),
    ('how-often-does-the-leaderboard-update', 'How often does the leaderboard update?',
     'The leaderboard refreshes every day. Your position can go up or down based on your recent activity.',
     'NL41370', 4, 4, 1, TIMESTAMPTZ '2026-07-24 00:00:00+00', FALSE, 6),
    ('how-is-my-ranking-calculated', 'How is my ranking calculated?',
     E'Your ranking is based on three factors, each normalised to a 0–1 scale and averaged into a Total Score:\n\n| Factor | What it measures |\n|---|---|\n| **IS Merge Performance** | How well your alphas perform in-sample, compared to others in your country |\n| **Uniqueness Score** | How original and diverse your alpha portfolio is |\n| **Days with Submission** | How consistently you submit — number of active submission days in the past 60 days |\n\nTotal Score = average of your three dimension ranks within your country.',
     'NL41370', 13, 13, 1, TIMESTAMPTZ '2026-07-24 00:00:00+00', FALSE, 7)
) AS v(slug, title, body, author_label, helpful_count, total_feedback_count, read_minutes, published_at, is_promoted, sort_order)
ON c.slug = 'wq-challenge-country'
ON CONFLICT (category_id, slug) DO NOTHING;
