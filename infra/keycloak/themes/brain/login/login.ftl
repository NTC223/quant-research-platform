<#import "template.ftl" as layout>
<@layout.registrationLayout displayMessage=!messagesPerField.existsError('username','password') displayInfo=false; section>
    <#if section = "header">
        ${msg("loginAccountTitle")}
    <#elseif section = "form">
        <div class="auth__container">
            <#if realm.password>
                <form class="auth__content" id="kc-form-login" onsubmit="login.disabled = true; return true;" action="${url.loginAction}" method="post">
                    <#if !usernameHidden??>
                        <div class="field form__field form__authentication">
                            <label for="username" class="form__label"><span>Email</span></label>
                            <div class="form__input">
                                <input tabindex="1" id="username" name="username" maxlength="255" value="${(login.username!'')}" type="text" autofocus autocomplete="off"
                                       aria-invalid="<#if messagesPerField.existsError('username','password')>true</#if>"/>
                            </div>
                            <div class="input__error">
                                <#if messagesPerField.existsError('username','password')>
                                    <span class="error" aria-live="polite">${kcSanitize(messagesPerField.getFirstError('username','password'))?no_esc}</span>
                                </#if>
                            </div>
                        </div>
                    </#if>

                    <div class="field form__field form__authentication">
                        <label for="password" class="form__label"><span>Password</span></label>
                        <div class="password-input">
                            <div class="password-input__content-input">
                                <div class="form__input password-input__input">
                                    <input tabindex="2" id="password" name="password" type="password" autocomplete="off"
                                           aria-invalid="<#if messagesPerField.existsError('username','password')>true</#if>"/>
                                </div>
                                <button class="password-input__visibility" type="button" aria-label="${msg('showPassword')}"
                                        aria-controls="password" data-password-toggle
                                        data-icon-show="eye" data-icon-hide="eye-slash"
                                        data-label-show="${msg('showPassword')}" data-label-hide="${msg('hidePassword')}">
                                    <i class="eye fitted icon" aria-hidden="true"></i>
                                </button>
                            </div>
                        </div>
                        <div class="input__error">
                            <#if usernameHidden?? && messagesPerField.existsError('username','password')>
                                <span class="error" aria-live="polite">${kcSanitize(messagesPerField.getFirstError('username','password'))?no_esc}</span>
                            </#if>
                        </div>
                        <#if realm.resetPasswordAllowed>
                            <div class="auth__forgot-password"><a tabindex="5" href="${url.loginResetCredentialsUrl}"><span>${msg("doForgotPassword")}</span></a></div>
                        </#if>
                    </div>

                    <input type="hidden" id="id-hidden-input" name="credentialId" <#if auth.selectedCredential?has_content>value="${auth.selectedCredential}"</#if>/>

                    <div class="field form__field form__field--button">
                        <button tabindex="4" class="button button--lg" name="login" id="kc-login" type="submit"><span>${msg("doLogIn")}</span></button>
                    </div>

                    <#if realm.registrationAllowed && !registrationDisabled??>
                        <div class="auth__sign-up">
                            <span>${msg("noAccount")}</span> <a tabindex="6" class="btn-blue" href="${url.registrationUrl}">${msg("doRegister")}</a>
                        </div>
                    </#if>
                </form>
                <script>
                    (function () {
                        var el = document.getElementById('username');
                        if (!el) return;
                        el.addEventListener('input', function () {
                            var v = el.value.replace(/[^\x21-\x7E]/g, '');
                            if (v !== el.value) el.value = v;
                        });
                    })();
                </script>
                <script type="module" src="${url.resourcesPath}/js/passwordVisibility.js"></script>
            </#if>
        </div>
    </#if>
</@layout.registrationLayout>
