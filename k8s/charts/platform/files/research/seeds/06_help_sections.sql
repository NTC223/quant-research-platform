SET search_path TO community, research, pool, auth, public;

INSERT INTO help_categories (slug, name, description, sort_order, parent_id)
SELECT v.slug, v.name, NULL, v.sort_order, p.id
FROM help_categories p
JOIN (VALUES
    ('research-consultant-role', 'Research consultant role', 1),
    ('referral-program', 'Referral Program', 2),
    ('background-check-to-become-a-consultant', 'Background check to become a consultant', 3),
    ('webinars', 'Webinars', 4),
    ('compensation', 'Compensation', 5),
    ('account-related', 'Account-related', 6),
    ('vision', 'Vision', 7),
    ('career-opportunity', 'Career Opportunity', 8),
    ('report-an-error', 'Report an error', 9),
    ('admin', 'Admin', 10)
) AS v(slug, name, sort_order) ON TRUE
WHERE p.slug = 'general-faqs'
ON CONFLICT (slug) DO NOTHING;

INSERT INTO help_articles (
    category_id, slug, title, body, author_label, helpful_count, total_feedback_count,
    read_minutes, published_at, is_promoted, sort_order
)
SELECT c.id, v.slug, v.title, 'Nội dung đang được cập nhật.', 'WorldQuant BRAIN', 0, 0, 1,
       TIMESTAMPTZ '2026-07-24 00:00:00+00', FALSE, v.sort_order
FROM help_categories c
JOIN (VALUES
    ('research-consultant-role', 'what-do-i-get-as-a-research-consultant', 'What do I get as a research consultant?', 1),
    ('research-consultant-role', 'do-i-need-to-pay-to-become-a-research-consultant', 'Do I need to pay to become a Research Consultant?', 2),
    ('research-consultant-role', 'can-i-become-a-brain-consultant-who-is-eligible', 'Can I become a BRAIN consultant? Who is eligible?', 3),
    ('research-consultant-role', 'i-am-currently-employed-can-i-still-apply-for-the-research-consultant-opportunity', 'I am currently employed. Can I still apply for the research consultant opportunity?', 4),
    ('research-consultant-role', 'will-i-become-a-consultant-when-i-achieve-10-000-points-in-the-worldquant-challenge', 'Will I become a consultant when I achieve 10,000 points in the WorldQuant Challenge?', 5),
    ('research-consultant-role', 'i-was-rejected-from-becoming-a-worldquant-brain-consultant-am-i-able-to-be-considered-for', 'I was rejected from becoming a WorldQuant BRAIN consultant. Am I able to be considered for the opportunity again in the future?', 6),
    ('research-consultant-role', 'i-became-a-gold-user-today-when-will-i-receive-an-invite-to-apply-for-the-research-consult', 'I became a gold user today. When will I receive an invite to apply for the research consultant role?', 7),
    ('research-consultant-role', 'can-candidates-under-18-years-of-age-become-research-consultants', 'Can candidates under 18 years of age become research consultants?', 8),
    ('research-consultant-role', 'do-consultants-need-programming-experience', 'Do consultants need programming experience?', 9),
    ('research-consultant-role', 'i-am-well-versed-in-java-c-and-c-is-there-a-way-that-i-can-use-those-languages', 'I am well versed in Java, C, and C++. Is there a way that I can use those languages?', 10),
    ('research-consultant-role', 'can-worldquant-university-wqu-students-and-or-alumni-participate-in-brain', 'Can WorldQuant University (WQU) students and/or alumni participate in BRAIN?', 11),
    ('research-consultant-role', 'i-am-a-consultant-at-worldquant-predictive-can-i-apply-for-the-research-consultant-opportu', 'I am a consultant at WorldQuant Predictive. Can I apply for the research consultant opportunity?', 12),
    ('referral-program', 'i-referred-my-friend-for-the-consultant-role-but-their-application-was-rejected-will-i-sti', 'I referred my friend for the consultant role but their application was rejected. Will I still receive a referral fee?', 1),
    ('referral-program', 'can-i-earn-referral-fee-if-i-refer-my-friend-to-a-competition-on-brain', 'Can I earn referral fee if I refer my friend to a competition on BRAIN?', 2),
    ('referral-program', 'as-a-brain-consultant-i-have-referred-my-friend-to-join-brain-can-i-help-my-friend-on-thei', 'As a BRAIN consultant, I have referred my friend to join BRAIN. Can I help my friend on their journey to become a BRAIN consultant?', 3),
    ('referral-program', 'what-counts-as-a-successful-referral', 'What counts as a successful referral?', 4),
    ('referral-program', 'what-can-i-expect-to-receive-if-i-successfully-refer-more-than-25-users', 'What can I expect to receive if I successfully refer more than 25 users?', 5),
    ('referral-program', 'how-can-i-redeem-my-referral-amount', 'How can I redeem my referral amount?', 6),
    ('referral-program', 'i-want-to-sign-up-on-brain-platform-are-there-any-other-benefits', 'I want to sign up on BRAIN platform. Are there any other benefits?', 7),
    ('referral-program', 'my-friend-forgot-to-enter-me-as-referrer-what-do-i-do-now', 'My friend forgot to enter me as referrer. What do I do now?', 8),
    ('referral-program', 'a-friend-has-referred-me-when-will-i-get-the-referral-bonus', 'A friend has referred me, when will I get the referral bonus?', 9),
    ('referral-program', 'is-there-a-time-limit-for-anyone-i-refer-to-create-a-brain-account-so-that-i-am-eligible-f', 'Is there a time limit for anyone I refer to create a BRAIN account so that I am eligible for a payment?', 10),
    ('referral-program', 'how-do-i-refer', 'How do I refer?', 11),
    ('referral-program', 'who-is-eligible-to-refer-through-this-program', 'Who is eligible to refer through this program?', 12),
    ('referral-program', 'is-your-question-not-answered-in-this-section', 'Is your question not answered in this section?', 13),
    ('background-check-to-become-a-consultant', 'why-is-background-check-important-what-happens-in-the-background-check', 'Why is background check important? What happens in the background check?', 1),
    ('background-check-to-become-a-consultant', 'what-does-my-conditional-consultant-status-mean', 'What does my "conditional consultant" status mean?', 2),
    ('background-check-to-become-a-consultant', 'what-happens-after-my-background-check-is-complete', 'What happens after my background check is complete?', 3),
    ('background-check-to-become-a-consultant', 'i-have-completed-my-background-check-in-vrc-do-i-have-to-do-it-again', 'I have completed my background check in VRC. Do I have to do it again?', 4),
    ('background-check-to-become-a-consultant', 'do-you-still-need-a-5-year-background-check-when-you-already-did-my-background-check-in-20', 'Do you still need a 5-year background check when you already did my background check in 2019?', 5),
    ('background-check-to-become-a-consultant', 'what-background-check-documents-do-i-need-to-submit-what-format-what-clarity', 'What Background check documents do I need to submit? What format? What clarity?', 6),
    ('background-check-to-become-a-consultant', 'i-submitted-my-documents-on-workday-but-i-have-not-received-any-confirmation-or-my-backgro', 'I submitted my documents on Workday but I have not received any confirmation. OR My background check is stuck for a long time. Who can help?', 7),
    ('background-check-to-become-a-consultant', 'are-you-going-to-call-my-previous-current-employer-s-if-so-what-information-will-you-discu', 'Are you going to call my previous / current employer(s)? If so, what information will you discuss with them?', 8),
    ('background-check-to-become-a-consultant', 'how-do-i-check-the-status-of-the-background-check', 'How do I check the status of the background check?', 9),
    ('webinars', 'what-webinar-software-will-be-used', 'What webinar software will be used?', 1),
    ('webinars', 'are-webinars-recorded', 'Are webinars recorded?', 2),
    ('webinars', 'i-missed-the-latest-webinar-is-there-another-one-coming-up-or-can-i-view-a-recording-of-th', 'I missed the latest webinar. Is there another one coming up or can I view a recording of the same?', 3),
    ('compensation', 'where-can-i-see-my-earnings', 'Where can I see my earnings?', 1),
    ('compensation', 'i-submitted-an-alpha-just-now-when-and-where-can-i-see-the-payment-for-it', 'I submitted an Alpha just now. When and where can I see the payment for it?', 2),
    ('compensation', 'i-see-earnings-on-the-website-but-i-have-not-received-any-payout-in-my-bank-account-why', 'I see earnings on the website, but I have not received any payout in my bank account. Why?', 3),
    ('account-related', 'how-do-i-delete-or-deactivate-my-account', 'How do I delete or deactivate my account?', 1),
    ('account-related', 'where-is-my-profile-how-can-i-change-my-password', 'Where is my profile? How can I change my password?', 2),
    ('account-related', 'can-i-be-a-user-on-worldquant-brain-if-i-work-in-a-financial-firm', 'Can I be a user on WorldQuant BRAIN, if I work in a financial firm?', 3),
    ('account-related', 'i-do-not-see-all-my-old-vrc-alphas-on-my-alphas-page-some-are-missing', 'I do not see all my old VRC Alphas on my Alphas page. Some are missing', 4),
    ('account-related', 'i-received-an-email-invitation-to-apply-for-the-research-consultant-but-my-account-is-lock', 'I received an email invitation to apply for the Research consultant, but my account is locked', 5),
    ('account-related', 'unable-to-sign-into-workday-workday-is-not-accepting-my-password', 'Unable to sign into Workday. Workday is not accepting my password', 6),
    ('account-related', 'how-do-i-reset-my-password', 'How do I reset my password?', 7),
    ('account-related', 'why-am-i-being-asked-to-sign-in-every-4-hours-can-i-have-the-always-signed-in-option', 'Why am I being asked to sign in every 4 hours? Can I have the "Always signed-in" option?', 8),
    ('vision', 'what-is-the-difference-between-a-mutual-fund-hedge-fund-and-a-quant-fund', 'What is the difference between a mutual fund, hedge fund and a quant fund?', 1),
    ('vision', 'why-is-worldquant-launching-brain', 'Why is WorldQuant launching BRAIN?', 2),
    ('vision', 'how-is-worldquant-brain-different-from-the-virtual-research-center-of-2019', 'How is WorldQuant BRAIN different from the Virtual Research Center of 2019?', 3),
    ('vision', 'i-am-an-ex-vrc-consultant-how-do-i-enroll-as-brain-research-consultant', 'I am an ex-VRC consultant. How do I enroll as BRAIN research consultant?', 4),
    ('career-opportunity', 'full-time-positions-for-consultants-in-worldquant', 'Full-time positions for consultants in WorldQuant', 1),
    ('report-an-error', 'what-can-i-do-if-the-brain-simulations-are-taking-a-long-time-to-run', 'What can I do if the BRAIN simulations are taking a long time to run?', 1),
    ('report-an-error', 'what-s-new-with-my-operator-access', 'What''s new with my operator access?', 2),
    ('report-an-error', 'brain-tips-troubleshooting-common-error-messages', '[BRAIN TIPS] Troubleshooting common error messages', 3),
    ('report-an-error', 'how-do-i-generate-a-har-file-when-requested-and-why-is-it-needed', 'How do I generate a HAR file when requested and why is it needed?', 4),
    ('report-an-error', 'worldquant-brain-is-experiencing-some-difficulties-please-contact-support-if-this-problem', 'WorldQuant BRAIN is experiencing some difficulties. Please contact support if this problem persists.', 5),
    ('report-an-error', 'i-am-facing-technical-issues-on-the-brain-platform-who-can-help', 'I am facing technical issues on the BRAIN platform. Who can help?', 6),
    ('report-an-error', 'what-is-the-error-you-have-reached-the-limit-of-concurrent-simulations', 'What is the error "You have reached the limit of concurrent simulations..."?', 7),
    ('report-an-error', 'the-website-is-taking-a-long-time-to-load-what-do-i-do-to-improve-the-speed', 'The website is taking a long time to load. What do I do to improve the speed?', 8),
    ('admin', 'can-i-get-a-copy-of-my-work-if-my-consulting-engagement-with-worldquant-brain-is-terminate', 'Can I get a copy of my work if my consulting engagement with WorldQuant BRAIN is terminated?', 1),
    ('admin', 'i-need-a-certificate-of-proof-to-attest-of-my-work-here-can-i-get-it', 'I need a certificate of proof to attest of my work here. Can I get it?', 2),
    ('admin', 'is-my-personal-data-private-and-safe', 'Is my personal data private and safe?', 3)
) AS v(section_slug, slug, title, sort_order) ON c.slug = v.section_slug
ON CONFLICT (category_id, slug) DO NOTHING;
