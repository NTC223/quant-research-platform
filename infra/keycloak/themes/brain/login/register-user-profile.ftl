<#import "template.ftl" as layout>
<#import "register-commons.ftl" as registerCommons>
<@layout.registrationLayout displayMessage=!messagesPerField.existsError('firstName','lastName','email','username','password','password-confirm','termsAccepted') displayInfo=false; section>
    <#if section = "header">
        ${msg("registerTitle")}
    <#elseif section = "form">
        <div class="auth__container">
            <form class="auth__content" id="kc-register-form" action="${url.registrationAction}" method="post">
                <div class="field form__field form__authentication">
                    <label for="firstName" class="form__label"><span>${msg("firstName")}</span></label>
                    <div class="form__input">
                        <input type="text" id="firstName" name="firstName" maxlength="100" data-rule="name" value="${(register.formData.firstName!'')}"
                               aria-invalid="<#if messagesPerField.existsError('firstName')>true</#if>"/>
                    </div>
                    <div class="input__error">
                        <#if messagesPerField.existsError('firstName')>
                            <span class="error" aria-live="polite">${kcSanitize(messagesPerField.get('firstName'))?no_esc}</span>
                        </#if>
                    </div>
                </div>

                <div class="field form__field form__authentication">
                    <label for="lastName" class="form__label"><span>${msg("lastName")}</span></label>
                    <div class="form__input">
                        <input type="text" id="lastName" name="lastName" maxlength="100" data-rule="name" value="${(register.formData.lastName!'')}"
                               aria-invalid="<#if messagesPerField.existsError('lastName')>true</#if>"/>
                    </div>
                    <div class="input__error">
                        <#if messagesPerField.existsError('lastName')>
                            <span class="error" aria-live="polite">${kcSanitize(messagesPerField.get('lastName'))?no_esc}</span>
                        </#if>
                    </div>
                </div>

                <div class="field form__field form__authentication">
                    <label for="email" class="form__label"><span>${msg("email")}</span></label>
                    <div class="form__input">
                        <input type="email" id="email" name="email" value="${(register.formData.email!'')}" autocomplete="email"
                               aria-invalid="<#if messagesPerField.existsError('email')>true</#if>"/>
                    </div>
                    <div class="input__error">
                        <#if messagesPerField.existsError('email')>
                            <span class="error" aria-live="polite">${kcSanitize(messagesPerField.get('email'))?no_esc}</span>
                        </#if>
                    </div>
                </div>

                <#if !realm.registrationEmailAsUsername>
                    <div class="field form__field form__authentication">
                        <label for="username" class="form__label"><span>${msg("username")}</span></label>
                        <div class="form__input">
                            <input type="text" id="username" name="username" maxlength="12" data-rule="username" value="${(register.formData.username!'')}" autocomplete="username"
                                   aria-invalid="<#if messagesPerField.existsError('username')>true</#if>"/>
                        </div>
                        <div class="input__error">
                            <#if messagesPerField.existsError('username')>
                                <span class="error" aria-live="polite">${kcSanitize(messagesPerField.get('username'))?no_esc}</span>
                            </#if>
                        </div>
                    </div>
                </#if>

                <#if passwordRequired??>
                    <div class="field form__field form__authentication">
                        <label for="password" class="form__label"><span>${msg("password")}</span></label>
                        <div class="password-input">
                            <div class="password-input__content-input">
                                <div class="form__input password-input__input">
                                    <input type="password" id="password" name="password" autocomplete="new-password"
                                           aria-invalid="<#if messagesPerField.existsError('password','password-confirm')>true</#if>"/>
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
                                    <input type="password" id="password-confirm" name="password-confirm"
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
                </#if>

                <@registerCommons.termsAcceptance/>

                <div class="field form__field form__field--button">
                    <button class="button button--lg" type="submit"><span>${msg("doRegister")}</span></button>
                </div>

                <div class="auth__sign-up">
                    <span><a class="btn-blue" href="${url.loginUrl}">${kcSanitize(msg("backToLogin"))?no_esc}</a></span>
                </div>
            </form>
            <script>
                document.querySelectorAll('#kc-register-form [data-rule]').forEach(function (el) {
                    el.addEventListener('input', function () {
                        var v = el.value;
                        if (el.dataset.rule === 'username') {
                            v = v.toLowerCase().replace(/[^a-z0-9._-]/g, '').slice(0, 12);
                        } else {
                            v = v.replace(/[^\p{L} ]/gu, '').replace(/ {2,}/g, ' ').replace(/^ /, '');
                        }
                        if (v !== el.value) el.value = v;
                    });
                });
            </script>
            <script type="module" src="${url.resourcesPath}/js/passwordVisibility.js"></script>
        </div>
    </#if>
</@layout.registrationLayout>
