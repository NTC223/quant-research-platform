export interface paths {
    "/": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["root__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admins/audit": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["list_audit_entries_api_v1_admins_audit_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admins/faq/articles": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["list_articles_api_v1_admins_faq_articles_get"];
        put?: never;
        post: operations["create_article_api_v1_admins_faq_articles_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admins/faq/articles/{id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["get_article_api_v1_admins_faq_articles__id__get"];
        put?: never;
        post?: never;
        delete: operations["delete_article_api_v1_admins_faq_articles__id__delete"];
        options?: never;
        head?: never;
        patch: operations["update_article_api_v1_admins_faq_articles__id__patch"];
        trace?: never;
    };
    "/api/v1/admins/faq/categories": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["list_categories_api_v1_admins_faq_categories_get"];
        put?: never;
        post: operations["create_category_api_v1_admins_faq_categories_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admins/faq/categories/{id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        delete: operations["delete_category_api_v1_admins_faq_categories__id__delete"];
        options?: never;
        head?: never;
        patch: operations["update_category_api_v1_admins_faq_categories__id__patch"];
        trace?: never;
    };
    "/api/v1/admins/me": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["get_admins_me_api_v1_admins_me_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admins/moderation/comments/{comment_id}/remove": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post: operations["remove_comment_endpoint_api_v1_admins_moderation_comments__comment_id__remove_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admins/moderation/comments/{comment_id}/restore": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post: operations["restore_comment_endpoint_api_v1_admins_moderation_comments__comment_id__restore_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admins/moderation/posts/{post_id}/pin": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put: operations["pin_post_endpoint_api_v1_admins_moderation_posts__post_id__pin_put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admins/moderation/posts/{post_id}/remove": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post: operations["remove_post_endpoint_api_v1_admins_moderation_posts__post_id__remove_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admins/moderation/posts/{post_id}/restore": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post: operations["restore_post_endpoint_api_v1_admins_moderation_posts__post_id__restore_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admins/moderation/queue": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["get_moderation_queue_api_v1_admins_moderation_queue_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admins/moderation/reasons": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["list_removal_reasons_api_v1_admins_moderation_reasons_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admins/moderation/removed": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["get_removed_list_api_v1_admins_moderation_removed_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admins/overview": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["get_overview_api_v1_admins_overview_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admins/overview/activity": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["get_overview_activity_api_v1_admins_overview_activity_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admins/overview/stats": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["get_overview_stats_api_v1_admins_overview_stats_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admins/requests": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["list_all_requests_api_v1_admins_requests_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admins/requests/{request_id}/status": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post: operations["update_request_status_api_v1_admins_requests__request_id__status_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admins/resources/runs": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["list_resource_runs_api_v1_admins_resources_runs_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admins/resources/summary": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["summarize_resources_api_v1_admins_resources_summary_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admins/staff": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["list_staff_members_api_v1_admins_staff_get"];
        put?: never;
        post: operations["grant_staff_api_v1_admins_staff_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admins/staff/candidates": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["search_candidates_api_v1_admins_staff_candidates_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admins/staff/{user_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        delete: operations["revoke_staff_api_v1_admins_staff__user_id__delete"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admins/topics": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["list_topics_api_v1_admins_topics_get"];
        put?: never;
        post: operations["create_topic_api_v1_admins_topics_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admins/topics/{topic_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        delete: operations["delete_topic_api_v1_admins_topics__topic_id__delete"];
        options?: never;
        head?: never;
        patch: operations["update_topic_api_v1_admins_topics__topic_id__patch"];
        trace?: never;
    };
    "/api/v1/admins/topics/{topic_id}/hide": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post: operations["hide_topic_api_v1_admins_topics__topic_id__hide_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admins/topics/{topic_id}/posts": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["list_topic_posts_admin_api_v1_admins_topics__topic_id__posts_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admins/topics/{topic_id}/unhide": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post: operations["unhide_topic_api_v1_admins_topics__topic_id__unhide_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/alphas/": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["list_alphas_api_v1_alphas__get"];
        put?: never;
        post: operations["create_new_alpha_api_v1_alphas__post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/alphas/catalog": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["get_catalog_endpoint_api_v1_alphas_catalog_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/alphas/filter-options": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["get_filter_options_api_v1_alphas_filter_options_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/alphas/validate": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post: operations["validate_alpha_api_v1_alphas_validate_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/alphas/{alpha_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["get_alpha_by_id_api_v1_alphas__alpha_id__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch: operations["update_existing_alpha_api_v1_alphas__alpha_id__patch"];
        trace?: never;
    };
    "/api/v1/alphas/{alpha_id}/rank-history": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["get_rank_history_api_v1_alphas__alpha_id__rank_history_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/alphas/{alpha_id}/submission": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["get_submission_api_v1_alphas__alpha_id__submission_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/alphas/{alpha_id}/submit": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post: operations["submit_alpha_api_v1_alphas__alpha_id__submit_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/auth/me": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["get_current_user_info_api_v1_auth_me_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/challenge/leaderboard": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["get_challenge_leaderboard_api_v1_challenge_leaderboard_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/challenge/me": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["get_my_challenge_points_api_v1_challenge_me_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/community/activity": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["get_site_activity_api_v1_community_activity_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/community/comments/{comment_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        delete: operations["delete_comment_endpoint_api_v1_community_comments__comment_id__delete"];
        options?: never;
        head?: never;
        patch: operations["update_comment_endpoint_api_v1_community_comments__comment_id__patch"];
        trace?: never;
    };
    "/api/v1/community/comments/{comment_id}/vote": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post: operations["vote_comment_endpoint_api_v1_community_comments__comment_id__vote_post"];
        delete: operations["unvote_comment_endpoint_api_v1_community_comments__comment_id__vote_delete"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/community/faq/articles/{article_slug}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["get_article_api_v1_community_faq_articles__article_slug__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/community/faq/categories": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["list_categories_api_v1_community_faq_categories_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/community/faq/categories/{category_slug}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["get_category_api_v1_community_faq_categories__category_slug__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/community/faq/promoted-articles": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["list_promoted_articles_api_v1_community_faq_promoted_articles_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/community/posts": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["list_all_posts_api_v1_community_posts_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/community/posts/{post_slug}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["get_post_detail_api_v1_community_posts__post_slug__get"];
        put?: never;
        post?: never;
        delete: operations["delete_post_endpoint_api_v1_community_posts__post_slug__delete"];
        options?: never;
        head?: never;
        patch: operations["update_post_endpoint_api_v1_community_posts__post_slug__patch"];
        trace?: never;
    };
    "/api/v1/community/posts/{post_slug}/comments": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["list_post_comments_api_v1_community_posts__post_slug__comments_get"];
        put?: never;
        post: operations["create_post_comment_api_v1_community_posts__post_slug__comments_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/community/posts/{post_slug}/vote": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post: operations["vote_post_endpoint_api_v1_community_posts__post_slug__vote_post"];
        delete: operations["unvote_post_endpoint_api_v1_community_posts__post_slug__vote_delete"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/community/search": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["search_community_api_v1_community_search_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/community/topics": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["list_topics_endpoint_api_v1_community_topics_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/community/topics/{topic_slug}/posts": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["list_topic_posts_api_v1_community_topics__topic_slug__posts_get"];
        put?: never;
        post: operations["create_topic_post_api_v1_community_topics__topic_slug__posts_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/community/uploads": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post: operations["upload_image_api_v1_community_uploads_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/community/uploads/{name}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["get_upload_api_v1_community_uploads__name__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/community/users/{username}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["get_user_profile_api_v1_community_users__username__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/community/users/{username}/activity": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["get_user_activity_api_v1_community_users__username__activity_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/community/users/{username}/comments": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["get_user_comments_api_v1_community_users__username__comments_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/community/users/{username}/posts": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["get_user_posts_api_v1_community_users__username__posts_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/data/fields": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["list_data_fields_api_v1_data_fields_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/health": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["health_check_api_v1_health_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/leaderboard": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["get_leaderboard_api_v1_leaderboard_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/profile": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["get_profile_api_v1_profile_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/profile/basic": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put: operations["save_basic_api_v1_profile_basic_put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/profile/education": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put: operations["save_education_api_v1_profile_education_put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/profile/employment": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put: operations["save_employment_api_v1_profile_employment_put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/profile/location": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put: operations["save_location_api_v1_profile_location_put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/profile/performance": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["get_performance_api_v1_profile_performance_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/ready": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["readiness_check_api_v1_ready_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/requests": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["list_my_requests_api_v1_requests_get"];
        put?: never;
        post: operations["create_new_request_api_v1_requests_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/requests/{request_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["get_request_detail_api_v1_requests__request_id__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/requests/{request_id}/attachments/{attachment_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["download_attachment_api_v1_requests__request_id__attachments__attachment_id__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/requests/{request_id}/comments": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post: operations["add_comment_to_request_api_v1_requests__request_id__comments_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/simulations/": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["list_simulations_api_v1_simulations__get"];
        put?: never;
        post: operations["create_new_simulation_api_v1_simulations__post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/simulations/{simulation_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["get_simulation_by_id_api_v1_simulations__simulation_id__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/simulations/{simulation_id}/cancel": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch: operations["cancel_simulation_run_api_v1_simulations__simulation_id__cancel_patch"];
        trace?: never;
    };
    "/api/v1/simulations/{simulation_id}/result": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["get_simulation_result_api_v1_simulations__simulation_id__result_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/simulations/{simulation_id}/self-correlation": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post: operations["request_self_correlation_api_v1_simulations__simulation_id__self_correlation_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/simulations/{simulation_id}/status": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["get_simulation_status_api_v1_simulations__simulation_id__status_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/users/{user_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get: operations["get_user_api_v1_users__user_id__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
}
export type webhooks = Record<string, never>;
export interface components {
    schemas: {
        ActivityBucket: {
            comments: number;
            end: string;
            posts: number;
            removed: number;
            start: string;
        };
        ActivityItemResponse: {
            body_excerpt: string;
            created_at: string;
            item_id: number;
            kind: string;
            post_comment_count: number;
            post_id: number;
            post_title: string;
            removal?: components["schemas"]["RemovalInfo"] | null;
            topic_id: number;
            topic_name: string;
            updated_at: string;
            vote_count: number;
        };
        ActivityListResponse: {
            items: components["schemas"]["ActivityItemResponse"][];
            page: number;
            pages: number;
            size: number;
            total: number;
        };
        ActivityResponse: {
            bucket: string;
            end: string;
            items: components["schemas"]["ActivityBucket"][];
            start: string;
        };
        AdminArticleDetailResponse: {
            author_label: string;
            body: string;
            category_id: number;
            helpful_count: number;
            id: number;
            is_promoted: boolean;
            published_at: string;
            read_minutes: number;
            slug: string;
            sort_order: number;
            title: string;
            total_feedback_count: number;
        };
        AdminArticleListResponse: {
            items: components["schemas"]["AdminArticleSummaryResponse"][];
        };
        AdminArticleSummaryResponse: {
            category_id: number;
            id: number;
            is_promoted: boolean;
            slug: string;
            sort_order: number;
            title: string;
            updated_at: string;
        };
        AdminCategoryListResponse: {
            items: components["schemas"]["AdminCategoryResponse"][];
        };
        AdminCategoryResponse: {
            article_count: number;
            child_count: number;
            description: string | null;
            id: number;
            name: string;
            parent_id: number | null;
            slug: string;
            sort_order: number;
        };
        AdminMeResponse: {
            role: "moderator" | "lead";
            user_id: number;
            username: string;
        };
        AdminRequestListResponse: {
            counts: {
                [key: string]: number;
            };
            items: components["schemas"]["AdminRequestSummary"][];
            page: number;
            pages: number;
            size: number;
            total: number;
        };
        AdminRequestStatusUpdate: {
            status: "open" | "awaiting_reply" | "solved";
        };
        AdminRequestSummary: {
            assignee_username?: string | null;
            category: string;
            created_at: string;
            help_type: string;
            id: number;
            last_activity_at: string;
            requester_username: string;
            status: "open" | "awaiting_reply" | "solved";
            subject: string;
        };
        AdminTopicListResponse: {
            items: components["schemas"]["AdminTopicResponse"][];
        };
        AdminTopicResponse: {
            created_at: string;
            description: string | null;
            hidden_at?: string | null;
            id: number;
            name: string;
            post_count: number;
            slug: string;
            sort_order: number;
            updated_at: string;
        };
        AlphaCreate: {
            code?: {
                [key: string]: unknown;
            } | null;
            description?: string | null;
            name: string;
            raw_code: string;
            settings?: components["schemas"]["SimulationSettings"] | null;
            tags: string[];
        };
        AlphaListResponse: {
            items: components["schemas"]["AlphaResponse"][];
            page: number;
            pages: number;
            size: number;
            total: number;
        };
        AlphaMetrics: {
            book_size?: number | null;
            daily_returns?: {
                [key: string]: unknown;
            } | null;
            fitness?: number | null;
            fitness_rating?: string | null;
            margin?: number | null;
            max_drawdown?: number | null;
            returns?: number | null;
            sharpe?: number | null;
            turnover?: number | null;
            universe?: string | null;
            yearly_metrics?: {
                [key: string]: unknown;
            } | null;
        };
        AlphaResponse: {
            code: {
                [key: string]: unknown;
            };
            created_at: string;
            description?: string | null;
            id: number;
            is_valid: boolean;
            metrics?: components["schemas"]["AlphaMetrics"] | null;
            name: string;
            owner_id: number;
            raw_code: string;
            status: components["schemas"]["AlphaStatus"];
            tags: string[];
            updated_at: string;
        };
        AlphaStatus: "draft" | "simulated" | "submitted" | "os_testing" | "rejected" | "live" | "decommissioned" | "active" | "archived";
        AlphaUpdate: {
            name?: string | null;
            tags?: string[] | null;
        };
        ArticleCreate: {
            author_label?: string | null;
            body: string;
            category_id: number;
            is_promoted: boolean;
            read_minutes: number;
            slug?: string | null;
            sort_order: number;
            title: string;
        };
        ArticleUpdate: {
            author_label?: string | null;
            body?: string | null;
            category_id?: number | null;
            is_promoted?: boolean | null;
            read_minutes?: number | null;
            slug?: string | null;
            sort_order?: number | null;
            title?: string | null;
        };
        AttachmentResponse: {
            content_type: string;
            created_at: string;
            filename: string;
            id: number;
            size_bytes: number;
            url: string;
        };
        AuditEntryResponse: {
            action: string;
            actor_kind: "staff" | "cli";
            actor_role_at_time?: ("moderator" | "lead") | null;
            actor_user_id: number | null;
            actor_username: string | null;
            after?: {
                [key: string]: unknown;
            } | null;
            before?: {
                [key: string]: unknown;
            } | null;
            created_at: string;
            id: number;
            reason?: string | null;
            target_id: number | null;
            target_type: string;
        };
        AuditListResponse: {
            items: components["schemas"]["AuditEntryResponse"][];
            page: number;
            pages: number;
            size: number;
            total: number;
        };
        BasicUpdate: {
            first_name?: string | null;
            gender?: ("male" | "female" | "other" | "prefer_not") | null;
            last_name?: string | null;
            legal_name?: string | null;
            phone?: string | null;
            photo_url?: string | null;
            show_name: boolean;
            show_photo: boolean;
            sms_consent: boolean;
        };
        Body_add_comment_to_request_api_v1_requests__request_id__comments_post: {
            body: string;
            files: string[];
            status?: ("open" | "awaiting_reply" | "solved") | null;
        };
        Body_create_new_request_api_v1_requests_post: {
            category: "IQC" | "My Account" | "Becoming a consultant" | "Compensation" | "Alphas / Super alphas" | "BRAIN platform" | "Competition" | "Referral Program" | "Genius Program" | "Biometrics" | "Training webinars" | "Miscellaneous";
            description: string;
            files: string[];
            help_type: "question" | "bug" | "feature";
            subject: string;
        };
        Body_upload_image_api_v1_community_uploads_post: {
            file: string;
        };
        CandidateListResponse: {
            items: components["schemas"]["CandidateResponse"][];
        };
        CandidateResponse: {
            active_role: ("moderator" | "lead") | null;
            email: string;
            full_name: string | null;
            user_id: number;
            username: string;
        };
        CatalogResponse: {
            catalog_version: string;
            fields: {
                [key: string]: unknown;
            }[];
            operators: {
                [key: string]: unknown;
            }[];
        };
        CategoryCreate: {
            description?: string | null;
            name: string;
            parent_id?: number | null;
            slug?: string | null;
            sort_order: number;
        };
        CategoryUpdate: {
            description?: string | null;
            name?: string | null;
            parent_id?: number | null;
            slug?: string | null;
            sort_order?: number | null;
        };
        ChallengeDay: {
            et_date: string;
            points: number;
        };
        ChallengeLeaderboardItem: {
            alpha_count: number;
            level: string;
            rank: number;
            total: number;
            user_id: number;
            username: string;
        };
        ChallengeLeaderboardResponse: {
            items: components["schemas"]["ChallengeLeaderboardItem"][];
            total: number;
        };
        ChallengeLedgerRow: {
            alpha_id?: number | null;
            alpha_name?: string | null;
            created_at: string;
            et_date: string;
            formula_version: string;
            points_awarded: number;
            points_raw: number;
        };
        ChallengeMeResponse: {
            alpha_count: number;
            daily: components["schemas"]["ChallengeDay"][];
            ledger: components["schemas"]["ChallengeLedgerRow"][];
            level: string;
            next_level?: string | null;
            next_level_threshold?: number | null;
            rank?: number | null;
            total: number;
        };
        CommentCreate: {
            body: string;
        };
        CommentListResponse: {
            items: components["schemas"]["CommentResponse"][];
            page: number;
            pages: number;
            size: number;
            total: number;
        };
        CommentResponse: {
            author_id: number;
            author_username: string;
            body: string;
            created_at: string;
            id: number;
            post_id: number;
            removal?: components["schemas"]["RemovalInfo"] | null;
            updated_at: string;
            vote_count: number;
            voted_by_me: boolean;
        };
        CommentUpdate: {
            body: string;
        };
        CorrelationInfo: {
            against?: number | null;
            correlated: number[];
            max?: number | null;
            skipped: boolean;
        };
        DataCategoryItem: {
            fields: number;
            name: string;
            regions: string[];
        };
        DataFieldItem: {
            category: string;
            description: string | null;
            name: string;
            type: string;
            unit: string | null;
        };
        DataFieldsResponse: {
            categories: components["schemas"]["DataCategoryItem"][];
            fields: components["schemas"]["DataFieldItem"][];
        };
        DayCount: {
            count: number;
            date: string;
        };
        EducationUpdate: {
            degree?: string | null;
            gpa?: number | null;
            graduation_year?: number | null;
            is_stem?: boolean | null;
            major?: string | null;
            max_gpa?: number | null;
            university?: string | null;
        };
        EmploymentUpdate: {
            is_employed: boolean;
        };
        HTTPValidationError: {
            detail?: components["schemas"]["ValidationError"][];
        };
        HelpArticleCategoryRef: {
            id: number;
            name: string;
            slug: string;
        };
        HelpArticleDetailResponse: {
            author_label: string;
            body: string;
            category: components["schemas"]["HelpArticleCategoryRef"];
            helpful_count: number;
            id: number;
            parent?: components["schemas"]["HelpArticleCategoryRef"] | null;
            published_at: string;
            read_minutes: number;
            related_articles: components["schemas"]["HelpArticleSummary"][];
            slug: string;
            title: string;
            total_feedback_count: number;
        };
        HelpArticleSummary: {
            id: number;
            slug: string;
            title: string;
        };
        HelpCategoryDetailResponse: {
            articles: components["schemas"]["HelpArticleSummary"][];
            description: string | null;
            id: number;
            name: string;
            parent?: components["schemas"]["HelpArticleCategoryRef"] | null;
            sections: components["schemas"]["HelpSectionResponse"][];
            slug: string;
        };
        HelpCategoryListResponse: {
            items: components["schemas"]["HelpCategoryResponse"][];
        };
        HelpCategoryResponse: {
            article_count: number;
            description: string | null;
            id: number;
            name: string;
            slug: string;
        };
        HelpPromotedArticle: {
            category_slug: string;
            id: number;
            slug: string;
            title: string;
        };
        HelpPromotedArticleListResponse: {
            items: components["schemas"]["HelpPromotedArticle"][];
        };
        HelpSectionResponse: {
            articles: components["schemas"]["HelpArticleSummary"][];
            id: number;
            name: string;
            slug: string;
        };
        LeaderboardItem: {
            alpha_id: number;
            alpha_name: string;
            author: string | null;
            datetime: string;
            metrics_snapshot: {
                [key: string]: unknown;
            } | null;
            rank_position: number | null;
            rank_score: number | null;
            rank_status: string;
        };
        LeaderboardResponse: {
            items: components["schemas"]["LeaderboardItem"][];
            total: number;
        };
        LocationUpdate: {
            city?: string | null;
            country?: string | null;
        };
        OsMetrics: {
            os_is_ratio?: number | null;
            pre_close_ratio?: number | null;
            pre_close_sharpe?: number | null;
            ref_backtest_info?: number | null;
            returns: number;
            sharpe: number;
            sharpe_125?: number | null;
            sharpe_250?: number | null;
            sharpe_500?: number | null;
            sharpe_60?: number | null;
        };
        OverviewResponse: {
            comments_24h: number;
            comments_7d: number;
            latest_audit: components["schemas"]["AuditEntryResponse"][];
            latest_comments: components["schemas"]["QueueItemResponse"][];
            latest_posts: components["schemas"]["QueueItemResponse"][];
            posts_24h: number;
            posts_7d: number;
            removed_7d: number;
        };
        OverviewStatsResponse: {
            current: components["schemas"]["StatsTotals"];
            days: number;
            oldest_open_request_hours?: number | null;
            oldest_open_request_id?: number | null;
            open_requests: number;
            previous: components["schemas"]["StatsTotals"];
            removed_by_reason: components["schemas"]["RemovedReasonCount"][];
            series: components["schemas"]["StatsDay"][];
            start: string;
            top_topics: components["schemas"]["TopTopic"][];
        };
        PerformanceResponse: {
            from_date: string;
            simulated: components["schemas"]["PerformanceSeries"];
            submitted: components["schemas"]["PerformanceSeries"];
            to_date: string;
        };
        PerformanceSeries: {
            by_day: components["schemas"]["DayCount"][];
            summary: components["schemas"]["SummaryRow"][];
        };
        PinRequest: {
            position?: number | null;
        };
        PostCreate: {
            body: string;
            title: string;
        };
        PostListResponse: {
            items: components["schemas"]["PostResponse"][];
            page: number;
            pages: number;
            size: number;
            total: number;
        };
        PostResponse: {
            author_id: number;
            author_username: string;
            body: string;
            comment_count: number;
            created_at: string;
            id: number;
            last_activity_at: string;
            pin_order?: number | null;
            removal?: components["schemas"]["RemovalInfo"] | null;
            slug: string;
            title: string;
            topic_id: number;
            updated_at: string;
            vote_count: number;
            voted_by_me: boolean;
        };
        PostUpdate: {
            body?: string | null;
            title?: string | null;
        };
        ProfileResponse: {
            city: string | null;
            country: string | null;
            degree: string | null;
            first_name: string | null;
            gender: ("male" | "female" | "other" | "prefer_not") | null;
            gpa: number | null;
            graduation_year: number | null;
            is_employed: boolean | null;
            is_stem: boolean | null;
            last_name: string | null;
            legal_name: string | null;
            major: string | null;
            max_gpa: number | null;
            phone: string | null;
            photo_url: string | null;
            public_id: string;
            show_name: boolean;
            show_photo: boolean;
            sms_consent: boolean;
            university: string | null;
            username: string;
        };
        QueueItemResponse: {
            author_id: number;
            author_username: string;
            body: string;
            created_at: string;
            excerpt: string;
            id: number;
            kind: "post" | "comment";
            pin_order?: number | null;
            post_id: number;
            post_title: string;
            topic_id: number;
            topic_name: string;
        };
        QueueResponse: {
            items: components["schemas"]["QueueItemResponse"][];
            page: number;
            pages: number;
            size: number;
            total: number;
        };
        RankHistoryItem: {
            datetime: string;
            rank_position: number | null;
            rank_score: number | null;
            rank_status: string;
        };
        RankHistoryResponse: {
            items: components["schemas"]["RankHistoryItem"][];
            total: number;
        };
        RemovalInfo: {
            label: string;
            note?: string | null;
            reason: "spam" | "harassment" | "inappropriate" | "private_info" | "off_topic" | "other";
        };
        RemovalReasonItem: {
            label: string;
            value: "spam" | "harassment" | "inappropriate" | "private_info" | "off_topic" | "other";
        };
        RemovalRequest: {
            note?: string | null;
            reason: "spam" | "harassment" | "inappropriate" | "private_info" | "off_topic" | "other";
        };
        RemovedItemResponse: {
            author_id: number;
            author_username: string;
            body: string;
            created_at: string;
            excerpt: string;
            id: number;
            kind: "post" | "comment";
            note: string | null;
            post_id: number;
            post_title: string;
            reason: "spam" | "harassment" | "inappropriate" | "private_info" | "off_topic" | "other";
            removed_at: string;
            removed_by: number | null;
            removed_by_username: string | null;
            topic_id: number;
            topic_name: string;
        };
        RemovedListResponse: {
            items: components["schemas"]["RemovedItemResponse"][];
            page: number;
            pages: number;
            size: number;
            total: number;
        };
        RemovedReasonCount: {
            count: number;
            label: string;
            reason: string;
        };
        RequestCommentResponse: {
            attachments?: components["schemas"]["AttachmentResponse"][];
            author_id: number;
            author_name: string;
            author_username: string;
            body: string;
            created_at: string;
            id: number;
            is_staff: boolean;
        };
        RequestDetail: {
            assignee_username?: string | null;
            attachments?: components["schemas"]["AttachmentResponse"][];
            category: string;
            comments?: components["schemas"]["RequestCommentResponse"][];
            created_at: string;
            description: string;
            help_type: string;
            id: number;
            last_activity_at: string;
            priority?: string | null;
            requester_id: number;
            requester_name: string;
            requester_username: string;
            status: "open" | "awaiting_reply" | "solved";
            subject: string;
            updated_at: string;
        };
        RequestListResponse: {
            items: components["schemas"]["RequestSummary"][];
            page: number;
            pages: number;
            size: number;
            total: number;
        };
        RequestSummary: {
            created_at: string;
            id: number;
            last_activity_at: string;
            status: "open" | "awaiting_reply" | "solved";
            subject: string;
        };
        ResourceRunItem: {
            alpha_id: number;
            cpu_seconds: number | null;
            cpu_usage_pct: number | null;
            outcome: string | null;
            ram_usage_mb: number | null;
            recorded_at: string;
            run_id: number;
            run_status: string;
            trigger_type: string;
            user_id: number;
            username: string;
            wall_seconds: number | null;
            worker_id: string | null;
        };
        ResourceRunPage: {
            items: components["schemas"]["ResourceRunItem"][];
            page: number;
            size: number;
            total: number;
        };
        ResourceSummaryItem: {
            cpu_seconds_total: number | null;
            key: string;
            label: string;
            oom_count: number;
            ram_mb_max: number | null;
            ram_mb_p50: number | null;
            ram_mb_p95: number | null;
            run_count: number;
            timeout_count: number;
            wall_seconds_total: number | null;
        };
        ResourceSummaryResponse: {
            date_from: string;
            date_to: string;
            group_by: "user" | "alpha" | "trigger_type";
            items: components["schemas"]["ResourceSummaryItem"][];
        };
        SearchResponse: {
            items: components["schemas"]["SearchResultItem"][];
            page: number;
            pages: number;
            query: string;
            size: number;
            topic_counts: components["schemas"]["SearchTopicCount"][];
            total: number;
            type_counts: components["schemas"]["SearchTypeCounts"];
        };
        SearchResultItem: {
            author_label: string;
            breadcrumb: string;
            created_at: string;
            href: string;
            id: number;
            result_type: "article" | "post";
            slug: string;
            snippet: string;
            title: string;
        };
        SearchTopicCount: {
            count: number;
            name: string;
            topic_id: number;
            topic_slug: string;
        };
        SearchTypeCounts: {
            all: number;
            articles: number;
            community: number;
        };
        SelfCorrelationDispatchResponse: {
            request_id: string;
        };
        SelfCorrelationRequest: {
            commit: boolean;
        };
        SimulationCreate: {
            alpha_id: number;
            end_date: string;
            settings?: components["schemas"]["SimulationSettings"];
            start_date: string;
            universe?: string | null;
        };
        SimulationListResponse: {
            items: components["schemas"]["SimulationResponse"][];
            page: number;
            pages: number;
            size: number;
            total: number;
        };
        SimulationResponse: {
            alpha_id: number;
            completed_at?: string | null;
            created_at: string;
            end_date: string;
            error_message?: string | null;
            id: number;
            progress: number;
            settings: {
                [key: string]: unknown;
            };
            start_date: string;
            started_at?: string | null;
            status: components["schemas"]["SimulationStatus"];
            universe: string;
            user_id: number;
        };
        SimulationResultResponse: {
            avg_trade_duration?: number | null;
            created_at: string;
            daily_returns: {
                [key: string]: unknown;
            };
            equity_curve: {
                [key: string]: unknown;
            };
            execution_time_seconds?: number | null;
            fitness?: number | null;
            fitness_rating?: string | null;
            id: number;
            is_gate?: {
                [key: string]: unknown;
            }[] | null;
            is_gate_pass?: boolean | null;
            margin?: number | null;
            max_drawdown: number;
            positions?: {
                [key: string]: unknown;
            } | null;
            returns: number;
            self_correlation_against_alpha_id?: number | null;
            self_correlation_checked_at?: string | null;
            self_correlation_correlated_alphas?: {
                [key: string]: unknown;
            }[] | null;
            self_correlation_error?: string | null;
            self_correlation_max?: number | null;
            self_correlation_min?: number | null;
            self_correlation_passed?: boolean | null;
            self_correlation_request_id?: string | null;
            sharpe: number;
            simulation_id: number;
            total_trades: number;
            train_test_metrics?: {
                [key: string]: unknown;
            } | null;
            turnover?: number | null;
            unit_warnings: {
                [key: string]: unknown;
            }[];
            volatility: number;
            win_rate?: number | null;
            yearly_metrics?: {
                [key: string]: unknown;
            } | null;
        };
        SimulationSettings: {
            book_size: number;
            decay: number;
            delay: number;
            nan_handling: string;
            neutralization: string;
            pasteurize: string;
            test_period_years: number;
            truncation: number;
            universe: string;
        };
        SimulationStatus: "pending" | "running" | "completed" | "failed" | "cancelled";
        SiteActivityItemResponse: {
            author_username: string;
            body_excerpt: string;
            created_at: string;
            item_id: number;
            kind: string;
            post_comment_count: number;
            post_id: number;
            post_title: string;
            topic_id: number;
            topic_name: string;
            updated_at: string;
            vote_count: number;
        };
        SiteActivityListResponse: {
            items: components["schemas"]["SiteActivityItemResponse"][];
        };
        StaffGrant: {
            user_id: number;
        };
        StaffListResponse: {
            items: components["schemas"]["StaffResponse"][];
        };
        StaffResponse: {
            email: string;
            full_name: string | null;
            granted_at: string;
            granted_by: number | null;
            granted_by_username: string | null;
            revoked_at: string | null;
            revoked_by: number | null;
            role: "moderator" | "lead";
            terms: components["schemas"]["StaffTermResponse"][];
            user_id: number;
            username: string;
        };
        StaffTermResponse: {
            granted_at: string;
            granted_by: number | null;
            granted_by_username: string | null;
            id: number;
            revoked_at: string | null;
            revoked_by: number | null;
            revoked_by_username: string | null;
            role: "moderator" | "lead";
        };
        StatsDay: {
            comments: number;
            date: string;
            posts: number;
            removed: number;
            requests: number;
        };
        StatsTotals: {
            comments: number;
            posts: number;
            removed: number;
            requests: number;
        };
        SubmissionResponse: {
            os_visible: boolean;
            status: string;
            validation_result?: components["schemas"]["ValidationResult"] | null;
        };
        SubmitResponse: {
            alpha_id: number;
            is_run_id: number;
            job_id: string;
            status: string;
        };
        SummaryRow: {
            count: number;
            end: string;
            key: "displayed_period" | "yesterday" | "current_period" | "previous_period" | "year_to_date" | "total";
            start: string;
        };
        TopTopic: {
            comments: number;
            id: number;
            name: string;
            posts: number;
        };
        TopicCreate: {
            description?: string | null;
            name: string;
            slug?: string | null;
            sort_order: number;
        };
        TopicListResponse: {
            items: components["schemas"]["TopicResponse"][];
        };
        TopicResponse: {
            created_at: string;
            description: string | null;
            id: number;
            name: string;
            post_count: number;
            slug: string;
            updated_at: string;
        };
        TopicUpdate: {
            description?: string | null;
            name?: string | null;
            slug?: string | null;
            sort_order?: number | null;
        };
        UploadResponse: {
            url: string;
        };
        UserMeResponse: {
            alphas_count: number;
            created_at: string;
            email: string;
            email_verified: boolean;
            id: number;
            is_active: boolean;
            roles: string[];
            simulations_count: number;
            updated_at: string;
            username: string;
        };
        UserProfileResponse: {
            comment_count: number;
            full_name: string | null;
            last_activity_at: string | null;
            member_since: string;
            photo_url?: string | null;
            post_count: number;
            username: string;
            vote_count: number;
        };
        UserResponse: {
            created_at: string;
            email: string;
            email_verified: boolean;
            id: number;
            is_active: boolean;
            updated_at: string;
            username: string;
        };
        ValidateRequest: {
            raw_code: string;
        };
        ValidateResponse: {
            dependencies?: {
                [key: string]: unknown;
            } | null;
            diagnostics: {
                [key: string]: unknown;
            }[];
            is_valid: boolean;
            warnings: {
                [key: string]: unknown;
            }[];
        };
        ValidationCheck: {
            detail: {
                [key: string]: unknown;
            };
            name: string;
            stage: number;
            status: "pass" | "fail" | "pending";
            threshold?: number | null;
            value?: number | null;
        };
        ValidationError: {
            ctx?: Record<string, never>;
            input?: unknown;
            loc: (string | number)[];
            msg: string;
            type: string;
        };
        ValidationResult: {
            checks: components["schemas"]["ValidationCheck"][];
            correlation?: components["schemas"]["CorrelationInfo"] | null;
            decision: string;
            os?: components["schemas"]["OsMetrics"] | null;
            reason?: string | null;
            settings_used: {
                [key: string]: unknown;
            };
            stage?: number | null;
        };
        VoteResponse: {
            vote_count: number;
            voted_by_me: boolean;
        };
    };
    responses: never;
    parameters: never;
    requestBodies: never;
    headers: never;
    pathItems: never;
}
export type $defs = Record<string, never>;
export interface operations {
    root__get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": {
                        [key: string]: unknown;
                    };
                };
            };
        };
    };
    list_audit_entries_api_v1_admins_audit_get: {
        parameters: {
            query?: {
                actor_user_id?: number | null;
                actor_status?: ("current" | "former") | null;
                actor_role?: ("moderator" | "lead") | null;
                action?: string | null;
                since?: string | null;
                until?: string | null;
                page?: number;
                size?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AuditListResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_articles_api_v1_admins_faq_articles_get: {
        parameters: {
            query?: {
                category_id?: number | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AdminArticleListResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    create_article_api_v1_admins_faq_articles_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ArticleCreate"];
            };
        };
        responses: {
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AdminArticleDetailResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_article_api_v1_admins_faq_articles__id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AdminArticleDetailResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    delete_article_api_v1_admins_faq_articles__id__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    update_article_api_v1_admins_faq_articles__id__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                id: number;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ArticleUpdate"];
            };
        };
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AdminArticleDetailResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_categories_api_v1_admins_faq_categories_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AdminCategoryListResponse"];
                };
            };
        };
    };
    create_category_api_v1_admins_faq_categories_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CategoryCreate"];
            };
        };
        responses: {
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AdminCategoryResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    delete_category_api_v1_admins_faq_categories__id__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    update_category_api_v1_admins_faq_categories__id__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                id: number;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CategoryUpdate"];
            };
        };
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AdminCategoryResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_admins_me_api_v1_admins_me_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AdminMeResponse"];
                };
            };
        };
    };
    remove_comment_endpoint_api_v1_admins_moderation_comments__comment_id__remove_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                comment_id: number;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RemovalRequest"];
            };
        };
        responses: {
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    restore_comment_endpoint_api_v1_admins_moderation_comments__comment_id__restore_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                comment_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    pin_post_endpoint_api_v1_admins_moderation_posts__post_id__pin_put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                post_id: number;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PinRequest"];
            };
        };
        responses: {
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    remove_post_endpoint_api_v1_admins_moderation_posts__post_id__remove_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                post_id: number;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RemovalRequest"];
            };
        };
        responses: {
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    restore_post_endpoint_api_v1_admins_moderation_posts__post_id__restore_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                post_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_moderation_queue_api_v1_admins_moderation_queue_get: {
        parameters: {
            query?: {
                kind?: "all" | "post" | "comment";
                topic_id?: number | null;
                since?: string | null;
                until?: string | null;
                page?: number;
                size?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["QueueResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_removal_reasons_api_v1_admins_moderation_reasons_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RemovalReasonItem"][];
                };
            };
        };
    };
    get_removed_list_api_v1_admins_moderation_removed_get: {
        parameters: {
            query?: {
                kind?: "all" | "post" | "comment";
                reason?: ("spam" | "harassment" | "inappropriate" | "private_info" | "off_topic" | "other") | null;
                page?: number;
                size?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RemovedListResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_overview_api_v1_admins_overview_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["OverviewResponse"];
                };
            };
        };
    };
    get_overview_activity_api_v1_admins_overview_activity_get: {
        parameters: {
            query: {
                from: string;
                to: string;
                bucket?: string;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ActivityResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_overview_stats_api_v1_admins_overview_stats_get: {
        parameters: {
            query?: {
                days?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["OverviewStatsResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_all_requests_api_v1_admins_requests_get: {
        parameters: {
            query?: {
                status?: ("open" | "awaiting_reply" | "solved") | null;
                q?: string | null;
                assignee?: ("me" | "unassigned") | null;
                page?: number;
                size?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AdminRequestListResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    update_request_status_api_v1_admins_requests__request_id__status_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                request_id: number;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AdminRequestStatusUpdate"];
            };
        };
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AdminRequestStatusUpdate"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_resource_runs_api_v1_admins_resources_runs_get: {
        parameters: {
            query?: {
                from?: string | null;
                to?: string | null;
                user_id?: number | null;
                alpha_id?: number | null;
                trigger_type?: string | null;
                outcome?: string | null;
                sort?: "ram" | "cpu" | "wall" | "recorded_at";
                page?: number;
                size?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ResourceRunPage"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    summarize_resources_api_v1_admins_resources_summary_get: {
        parameters: {
            query: {
                group_by: "user" | "alpha" | "trigger_type";
                from?: string | null;
                to?: string | null;
                limit?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ResourceSummaryResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_staff_members_api_v1_admins_staff_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["StaffListResponse"];
                };
            };
        };
    };
    grant_staff_api_v1_admins_staff_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["StaffGrant"];
            };
        };
        responses: {
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["StaffResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    search_candidates_api_v1_admins_staff_candidates_get: {
        parameters: {
            query: {
                q: string;
                limit?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CandidateListResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    revoke_staff_api_v1_admins_staff__user_id__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                user_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_topics_api_v1_admins_topics_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AdminTopicListResponse"];
                };
            };
        };
    };
    create_topic_api_v1_admins_topics_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TopicCreate"];
            };
        };
        responses: {
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AdminTopicResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    delete_topic_api_v1_admins_topics__topic_id__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                topic_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    update_topic_api_v1_admins_topics__topic_id__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                topic_id: number;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["TopicUpdate"];
            };
        };
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AdminTopicResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    hide_topic_api_v1_admins_topics__topic_id__hide_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                topic_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AdminTopicResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_topic_posts_admin_api_v1_admins_topics__topic_id__posts_get: {
        parameters: {
            query?: {
                page?: number;
                size?: number;
            };
            header?: never;
            path: {
                topic_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PostListResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    unhide_topic_api_v1_admins_topics__topic_id__unhide_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                topic_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AdminTopicResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_alphas_api_v1_alphas__get: {
        parameters: {
            query?: {
                page?: number;
                size?: number;
                status_filter?: components["schemas"]["AlphaStatus"] | null;
                exclude_status?: components["schemas"]["AlphaStatus"] | null;
                submitted?: boolean | null;
                owner_id?: number | null;
                q?: string | null;
                sort?: "created_at" | "updated_at" | "name";
                order?: "asc" | "desc";
                filters?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AlphaListResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    create_new_alpha_api_v1_alphas__post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AlphaCreate"];
            };
        };
        responses: {
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AlphaResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_catalog_endpoint_api_v1_alphas_catalog_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CatalogResponse"];
                };
            };
        };
    };
    get_filter_options_api_v1_alphas_filter_options_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": {
                        [key: string]: string[];
                    };
                };
            };
        };
    };
    validate_alpha_api_v1_alphas_validate_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ValidateRequest"];
            };
        };
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ValidateResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_alpha_by_id_api_v1_alphas__alpha_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                alpha_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AlphaResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    update_existing_alpha_api_v1_alphas__alpha_id__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                alpha_id: number;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AlphaUpdate"];
            };
        };
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AlphaResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_rank_history_api_v1_alphas__alpha_id__rank_history_get: {
        parameters: {
            query?: {
                date_from?: string | null;
                date_to?: string | null;
                limit?: number;
                offset?: number;
            };
            header?: never;
            path: {
                alpha_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RankHistoryResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_submission_api_v1_alphas__alpha_id__submission_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                alpha_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SubmissionResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    submit_alpha_api_v1_alphas__alpha_id__submit_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                alpha_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SubmitResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_current_user_info_api_v1_auth_me_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["UserMeResponse"];
                };
            };
        };
    };
    get_challenge_leaderboard_api_v1_challenge_leaderboard_get: {
        parameters: {
            query?: {
                limit?: number;
                offset?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ChallengeLeaderboardResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_my_challenge_points_api_v1_challenge_me_get: {
        parameters: {
            query?: {
                ledger_limit?: number;
                ledger_offset?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ChallengeMeResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_site_activity_api_v1_community_activity_get: {
        parameters: {
            query?: {
                limit?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SiteActivityListResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    delete_comment_endpoint_api_v1_community_comments__comment_id__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                comment_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    update_comment_endpoint_api_v1_community_comments__comment_id__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                comment_id: number;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CommentUpdate"];
            };
        };
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CommentResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    vote_comment_endpoint_api_v1_community_comments__comment_id__vote_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                comment_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["VoteResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    unvote_comment_endpoint_api_v1_community_comments__comment_id__vote_delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                comment_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["VoteResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_article_api_v1_community_faq_articles__article_slug__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                article_slug: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HelpArticleDetailResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_categories_api_v1_community_faq_categories_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HelpCategoryListResponse"];
                };
            };
        };
    };
    get_category_api_v1_community_faq_categories__category_slug__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                category_slug: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HelpCategoryDetailResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_promoted_articles_api_v1_community_faq_promoted_articles_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HelpPromotedArticleListResponse"];
                };
            };
        };
    };
    list_all_posts_api_v1_community_posts_get: {
        parameters: {
            query?: {
                page?: number;
                size?: number;
                sort?: "newest" | "activity" | "votes" | "comments";
                order?: "asc" | "desc";
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PostListResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_post_detail_api_v1_community_posts__post_slug__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                post_slug: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PostResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    delete_post_endpoint_api_v1_community_posts__post_slug__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                post_slug: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    update_post_endpoint_api_v1_community_posts__post_slug__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                post_slug: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PostUpdate"];
            };
        };
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PostResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_post_comments_api_v1_community_posts__post_slug__comments_get: {
        parameters: {
            query?: {
                page?: number;
                size?: number;
                sort?: "date" | "votes";
                order?: "asc" | "desc";
            };
            header?: never;
            path: {
                post_slug: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CommentListResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    create_post_comment_api_v1_community_posts__post_slug__comments_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                post_slug: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CommentCreate"];
            };
        };
        responses: {
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CommentResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    vote_post_endpoint_api_v1_community_posts__post_slug__vote_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                post_slug: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["VoteResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    unvote_post_endpoint_api_v1_community_posts__post_slug__vote_delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                post_slug: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["VoteResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    search_community_api_v1_community_search_get: {
        parameters: {
            query: {
                q: string;
                type?: "all" | "articles" | "community";
                topic_id?: number | null;
                page?: number;
                size?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SearchResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_topics_endpoint_api_v1_community_topics_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TopicListResponse"];
                };
            };
        };
    };
    list_topic_posts_api_v1_community_topics__topic_slug__posts_get: {
        parameters: {
            query?: {
                page?: number;
                size?: number;
                sort?: "newest" | "activity" | "votes" | "comments";
                order?: "asc" | "desc";
            };
            header?: never;
            path: {
                topic_slug: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PostListResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    create_topic_post_api_v1_community_topics__topic_slug__posts_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                topic_slug: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PostCreate"];
            };
        };
        responses: {
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PostResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    upload_image_api_v1_community_uploads_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "multipart/form-data": components["schemas"]["Body_upload_image_api_v1_community_uploads_post"];
            };
        };
        responses: {
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["UploadResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_upload_api_v1_community_uploads__name__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                name: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_user_profile_api_v1_community_users__username__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                username: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["UserProfileResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_user_activity_api_v1_community_users__username__activity_get: {
        parameters: {
            query?: {
                page?: number;
                size?: number;
                kind?: ("post" | "comment") | null;
                sort?: "recent" | "newest" | "votes" | "comments";
            };
            header?: never;
            path: {
                username: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ActivityListResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_user_comments_api_v1_community_users__username__comments_get: {
        parameters: {
            query?: {
                page?: number;
                size?: number;
            };
            header?: never;
            path: {
                username: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CommentListResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_user_posts_api_v1_community_users__username__posts_get: {
        parameters: {
            query?: {
                page?: number;
                size?: number;
            };
            header?: never;
            path: {
                username: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PostListResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_data_fields_api_v1_data_fields_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["DataFieldsResponse"];
                };
            };
        };
    };
    health_check_api_v1_health_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": {
                        [key: string]: unknown;
                    };
                };
            };
        };
    };
    get_leaderboard_api_v1_leaderboard_get: {
        parameters: {
            query?: {
                date?: string | null;
                limit?: number;
                offset?: number;
                user_id?: number | null;
                rank_status?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LeaderboardResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_profile_api_v1_profile_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProfileResponse"];
                };
            };
        };
    };
    save_basic_api_v1_profile_basic_put: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["BasicUpdate"];
            };
        };
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProfileResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    save_education_api_v1_profile_education_put: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["EducationUpdate"];
            };
        };
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProfileResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    save_employment_api_v1_profile_employment_put: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["EmploymentUpdate"];
            };
        };
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProfileResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    save_location_api_v1_profile_location_put: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["LocationUpdate"];
            };
        };
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProfileResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_performance_api_v1_profile_performance_get: {
        parameters: {
            query?: {
                from?: string | null;
                to?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PerformanceResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    readiness_check_api_v1_ready_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": {
                        [key: string]: unknown;
                    };
                };
            };
        };
    };
    list_my_requests_api_v1_requests_get: {
        parameters: {
            query?: {
                status?: ("open" | "awaiting_reply" | "solved") | null;
                q?: string | null;
                page?: number;
                size?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RequestListResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    create_new_request_api_v1_requests_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "multipart/form-data": components["schemas"]["Body_create_new_request_api_v1_requests_post"];
            };
        };
        responses: {
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RequestDetail"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_request_detail_api_v1_requests__request_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                request_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RequestDetail"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    download_attachment_api_v1_requests__request_id__attachments__attachment_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                request_id: number;
                attachment_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    add_comment_to_request_api_v1_requests__request_id__comments_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                request_id: number;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "multipart/form-data": components["schemas"]["Body_add_comment_to_request_api_v1_requests__request_id__comments_post"];
            };
        };
        responses: {
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RequestCommentResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_simulations_api_v1_simulations__get: {
        parameters: {
            query?: {
                page?: number;
                size?: number;
                alpha_id?: number | null;
                status_filter?: components["schemas"]["SimulationStatus"] | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SimulationListResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    create_new_simulation_api_v1_simulations__post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SimulationCreate"];
            };
        };
        responses: {
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SimulationResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_simulation_by_id_api_v1_simulations__simulation_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                simulation_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SimulationResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    cancel_simulation_run_api_v1_simulations__simulation_id__cancel_patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                simulation_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SimulationResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_simulation_result_api_v1_simulations__simulation_id__result_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                simulation_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SimulationResultResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    request_self_correlation_api_v1_simulations__simulation_id__self_correlation_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                simulation_id: number;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SelfCorrelationRequest"];
            };
        };
        responses: {
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["SelfCorrelationDispatchResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_simulation_status_api_v1_simulations__simulation_id__status_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                simulation_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": {
                        [key: string]: unknown;
                    };
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_user_api_v1_users__user_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                user_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["UserResponse"];
                };
            };
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
}
