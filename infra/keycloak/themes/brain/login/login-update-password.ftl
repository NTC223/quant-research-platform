<#import "template.ftl" as layout>
<@layout.registrationLayout displayMessage=!messagesPerField.existsError('password','password-confirm'); section>
    <#if section = "header">
        ${msg("updatePasswordTitle")}
    <#elseif section = "form">
        <div class="auth__container">
            <form class="auth__content" id="kc-passwd-update-form" action="${url.loginAction}" method="post">
                <div class="field form__field form__authentication">
                    <label for="password-new" class="form__label"><span>${msg("passwordNew")}</span></label>
                    <div class="password-input">
                        <div class="password-input__content-input">
                            <div class="form__input password-input__input">
                                <input type="password" id="password-new" name="password-new" autofocus autocomplete="new-password"
                                       aria-invalid="<#if messagesPerField.existsError('password','password-confirm')>true</#if>"/>
                            </div>
                            <button class="password-input__visibility" type="button" aria-label="${msg('showPassword')}"
                                    aria-controls="password-new" data-password-toggle
                                    data-icon-show="eye" data-icon-hide="eye-slash"
                                    data-label-show="${msg('showPassword')}" data-label-hide="${msg('hidePassword')}">
                                <i class="eye fitted icon" aria-hidden="true"></i>
                            </button>
                        </div>
                    </div>
                    <div class="input__error">
                        <#if messagesPerField.existsError('password')>
                            <span class="error" aria-live="polite">${kcSanitize(messagesPerField.get('password'))?no_esc}</span>
                        </#if>
                    </div>
                </div>

                <div class="field form__field form__authentication">
                    <label for="password-confirm" class="form__label"><span>${msg("passwordConfirm")}</span></label>
                    <div class="password-input">
                        <div class="password-input__content-input">
                            <div class="form__input password-input__input">
                                <input type="password" id="password-confirm" name="password-confirm" autocomplete="new-password"
                                       aria-invalid="<#if messagesPerField.existsError('password-confirm')>true</#if>"/>
                            </div>
                            <button class="password-input__visibility" type="button" aria-label="${msg('showPassword')}"
                                    aria-controls="password-confirm" data-password-toggle
                                    data-icon-show="eye" data-icon-hide="eye-slash"
                                    data-label-show="${msg('showPassword')}" data-label-hide="${msg('hidePassword')}">
                                <i class="eye fitted icon" aria-hidden="true"></i>
                            </button>
                        </div>
                    </div>
                    <div class="input__error">
                        <#if messagesPerField.existsError('password-confirm')>
                            <span class="error" aria-live="polite">${kcSanitize(messagesPerField.get('password-confirm'))?no_esc}</span>
                        </#if>
                    </div>
                </div>

                <div class="field form__field">
                    <label class="form__label" style="font-weight:400;">
                        <input type="checkbox" id="logout-sessions" name="logout-sessions" value="on" checked>
                        <span>${msg("logoutOtherSessions")}</span>
                    </label>
                </div>

                <div class="field form__field form__field--button">
                    <button class="button button--lg" type="submit"><span>${msg("updatePasswordTitle")}</span></button>
                </div>
            </form>
        </div>
        <script type="module" src="${url.resourcesPath}/js/passwordVisibility.js"></script>
    </#if>
</@layout.registrationLayout>
