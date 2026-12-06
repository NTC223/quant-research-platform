SET search_path TO community, research, pool, auth, public;

INSERT INTO topics (slug, name, description, sort_order) VALUES
    ('general-discussion', 'General Discussion', 'A place for users to discuss subjects that don''t quite fit in the other threads.', 1),
    ('vietnam-users-forum', 'Vietnam Users Forum', 'A forum for research topics and Q&A for Vietnamese users.', 2),
    ('alpha-ideas-strategy-discussion', 'Alpha Ideas & Strategy Discussion', 'A place to discuss alpha ideas, strategies, and approaches to alpha research.', 3),
    ('brain-tips', 'BRAIN TIPS', 'Useful tips from BRAIN experts to help you improve your alpha performance.', 4),
    ('getting-started-with-research', 'Getting started with Research', 'Forum thread for all things research, explained in layman terms.', 5),
    ('research-papers-for-users', 'Research Papers for Users', 'Research papers shared for the community.', 6),
    ('global-research-webinars', 'Global Research webinars (Users)', 'Recordings and discussion for global research webinars.', 7),
    ('quant-chess-football', 'Quant-Chess-Football', 'What do you get when you mix quants, soccer, and chess?', 8)
ON CONFLICT (slug) DO NOTHING;
