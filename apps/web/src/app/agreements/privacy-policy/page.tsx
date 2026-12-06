import type { Metadata } from 'next';

import { SUPPORT_EMAIL } from '@/lib/support';

export const metadata: Metadata = { title: 'Privacy Policy' };

type Block =
  | { h: string }
  | { p: string }
  | { ul: string[] }
  | { table: string[][] };

const BLOCKS: Block[] = [
  { h: 'WorldQuant BRAIN Privacy Policy' },
  {
    p: 'This Privacy Policy (the “Privacy Policy”) describes the information WorldQuant, LLC and its affiliates and subsidiaries (“WorldQuant,” “we,” “us,” or “our”) may collect when you use the WorldQuant BRAIN platform (the “Platform”), and/or any capability, software or service that may be made available through the Platform (the “Services”) and how we may use that information. For clarity, this Privacy Policy applies to all individuals who sign up to use the Platform and gain access to the Services (each, a “User” and collectively, “Users”), including those Users who are subsequently engaged as a research consultant or research service provider for WorldQuant (each, a “BRAIN Consultant” and collectively, “BRAIN Consultants”) and anyone else who visits the Platform (together with Users and BRAIN Consultants, “you” or “your”).',
  },
  {
    p: 'By clicking on the checkbox agreeing to this Privacy Policy when signing up to be a User, and/or signing a definitive written consulting agreement with WorldQuant to become a BRAIN Consultant, you accept the terms of this Privacy Policy as it may be amended from time to time. As we update and expand our Services, this Privacy Policy may change, so we suggest that you check back to this page from time to time. This Privacy Policy is incorporated into, and is part of, the Platform’s Terms of Use and any agreement you may enter into with us in connection with the Services.',
  },

  { h: 'Information We Collect' },
  {
    p: 'In order to use the Platform and Services, we may ask you to provide certain personal information to us. We may also collect certain information from your computer when you visit the Platform.',
  },
  { h: 'Information That You Provide To Us' },
  {
    p: 'We collect personal information when you register to use the Services on the Platform and/or submit information or materials on the Platform, including, for example, when you apply to become a User or submit other information or materials on or through the Platform or the Services, send us an e-mail, or in any other way submit personal information to us via the Platform.',
  },
  { p: 'The personal information we may collect from Users includes:' },
  {
    ul: [
      'Contact information you provide to us (such as name, postal address, e-mail address and telephone and/or mobile phone numbers);',
      'Information related to your occupation you may provide when you register for the Platform;',
      'E-mail address and password when you register to use the Platform; and',
      'Other information you may provide to us through the “Contact Us” or similar features.',
    ],
  },
  { p: 'The personal information we may additionally collect from BRAIN Consultants includes:' },
  {
    ul: [
      'Contact information, residential address history, national identification document(s), certain demographic information (where applicable and in accordance with applicable law), employment history (to the extent applicable) and other information contained in your background check application documents; and',
      'In select jurisdictions, certain biometric information to validate your identity each time you log in to the Platform in order to continue to use the Services in connection with your engagement as a BRAIN Consultant.',
    ],
  },
  { h: 'Information That We Automatically Collect From You' },
  {
    p: 'We may also automatically collect the following information from the computers and devices you use to access the Platform and/or the Services: your operating system type or mobile device model; the browser type, domain, and other system settings; the language your system uses; and non-precise geolocation data, including the country and time zone of your device. Browsers routinely send these types of information to web servers. Our server logs also record the Internet Protocol ("IP") addresses of the computers and devices you use to interact with the Platform and/or the Services. An IP address is a unique identifier that computers and devices use to identify and communicate with each other on the Internet. To the extent that IP addresses, geolocation data, or similar identifiers are considered personal data or information under applicable law, we will treat these identifiers as such in accordance with applicable law. Similarly, to the extent that non-personal data or information is combined with personal data information, we treat the combined information as personal data or information for the purposes of this Privacy Policy.',
  },
  {
    p: 'We collect this information by automated or electronic means, using technologies such as cookies, pixel tags and web beacons, browser analysis tools, and web server logs. These technologies allow us to provide, protect, and improve our products and services, such as by personalizing content, understanding user behavior, and offering a safer experience. We also use these technologies to provide you with personalized advertisements, including on third-party websites and applications, and to determine the effectiveness of our promotional campaigns.',
  },
  {
    p: 'For more information on our use of cookies and other tracking technologies, including use for analytics and advertising purposes, please see our Cookie Policy.',
  },
  { h: 'Information We Obtain From Other Sources' },
  {
    p: 'We may also get information about you from third parties. For example, our business partners or vendors may give us information about you (such as professional service providers who may provide information for us to carry out credit and money laundering checks, among other things). We may combine this information with personal information that you provide to us. In such cases, the information will be treated as personal information in accordance with this Privacy Policy.',
  },

  { h: 'How We Use Your Information' },
  { p: 'We use your personal information for the following purposes:' },
  {
    ul: [
      'in order to comply with applicable law and regulations;',
      'in order to establish, exercise or defend our legal rights or for the purpose of legal proceedings; or',
      'to the extent we have obtained your consent.',
      'to operate, maintain or improve the Platform, the Services or our business;',
      'to contact you or respond to your requests or inquiries;',
      'to consider you for employment or business opportunities;',
      'to support auditing, legal or compliance functions;',
      'to provide our products and services;',
      'to create and manage online accounts;',
      'to send promotional materials, alerts and other communications, which may be through the Platform or outside of the Platform, such as via e-mail or through third party Platforms and/or apps;',
      'to optimize the Platform and/or Services and understand usage patterns and user behavior;',
      'to communicate about, and administer participation in, special events; promotions, programs, offers, surveys, contests and market research; and/or',
      'to maintain our internal records.',
    ],
  },
  {
    p: 'We may also use publicly available information (as that term is defined by applicable law) or information that does not identify you (including information that has been aggregated or de-identified as those terms are defined by applicable law) for any purpose to the extent permitted by applicable law.',
  },

  { h: 'How We Disclose Your Information' },
  { p: 'We may disclose your information under the following circumstances:' },
  {
    ul: [
      'within our organization, including to our affiliates.',
      'to service providers, including our subcontractors, agents and any person who provides professional, legal, tax or accounting advice, runs background check and verification services on BRAIN Consultants or provides other services to us in order to provide a better service and user experience. All such service providers are required to maintain the confidentiality of such information to the extent they receive it. We will disclose your personal information only for legitimate, justifiable, necessary, specific and explicit purposes, and will only disclose the personal information necessary for providing services.',
      'to our vendors and other parties for analytics and advertising related purposes. These parties may act as our service providers, or in certain contexts, independently decide how to process your information. We work with agencies, ad networks, technology providers, and other third parties to place ads about our products and services on other websites and services. For example, we place ads though Google that you may view on Google’s platforms as well as on other websites and services. As part of this process, we incorporate tracking technologies into our own Service as well as into our ads displayed on other websites and services. Some of these tracking technologies may track your activities over time and across non-affiliated services or obtain or infer information about you for purposes of showing you relevant advertising based on your preferences and interests (“targeted advertising”);',
      'to our third party business partners and/or with other third parties for the purposes as stated in this Privacy Policy or for other purposes disclosed to you.',
      'as required by, or to comply with, applicable law, regulation, court process or other statutory requirement or to enforce our legal rights or agreements with you or others',
      'to respond to requests from any regulatory, supervisory or governmental authorities',
      'where we have reason to believe that someone is causing injury to or interference with our rights or property, other users of the Platform or Services, or anyone else that could be harmed by such activities.',
      'if we or any of our affiliates are involved in a transaction of merger, division, liquidation, acquisition or sale of assets or business, your information may be disclosed in connection with the transaction.',
      'for other purposes not specifically stated in this Privacy Policy with notice to you and your consent.',
      'where you direct us to disclose the information.',
    ],
  },
  {
    p: 'We may also disclose publicly available information (as that term is defined by applicable law) or information that does not identify you (including information that has been aggregated or de-identified as those terms are defined by applicable law) to the extent permitted by applicable law.',
  },

  { h: 'International Transfer of Information' },
  {
    p: 'We are based in the U.S. and the information we collect is governed by U.S. law. Some of the uses and disclosures of information mentioned in this Privacy Policy may involve the transfer and processing of your personal information to and in various countries that may have different levels of privacy protection than your home country.',
  },
  {
    p: 'Where your information is transferred outside of your jurisdiction, we will take measures designed to ensure that the transfer is subject to appropriate safety measures and in a manner consistent with legal requirements, such as through standard contractual clauses.',
  },

  { h: 'Right to Opt In and Opt Out' },
  {
    p: 'You may have the right to "opt in" and "opt out" of certain of our uses of your personal information. For example, at the time you are requested to provide personal information (for example, when you fill out an online application), you may have the opportunity to elect not to have your personal information shared with other entities for marketing purposes. You can also make such requests by sending an e-mail to ' + SUPPORT_EMAIL + '.',
  },
  {
    p: 'You can also opt-out of receiving certain emails from us by following the unsubscribe instructions near the bottom of such emails, or by emailing us as set out in the “Contact Us” section below with the word UNSUBSCRIBE in the subject field of the email. Please note that you cannot opt-out of transactional messages.',
  },

  { h: 'Data Retention' },
  {
    p: 'We will hold your personal information on our systems for the longest of the following periods: (a) as long as is necessary for the relevant activity or as long as is set out in any relevant agreement you enter into with us; (b) the length of time it is reasonable to keep records to demonstrate compliance with professional or legal obligations; (c) any retention period that is required by law; or (d) the end of the period in which litigation or investigations might arise in respect of your use of our Platform and/or the Services that we provide to you.',
  },

  { h: 'Security' },
  {
    p: 'We utilize reasonable security measures appropriate to the provision of the Platform and/or Services, such as reasonable administrative, technical, personnel, and physical measures designed to: (a) help protect personal information against loss, theft, unauthorized use, disclosure, destruction, or modification. However, while we will endeavor to protect the security and integrity of your personal information, due to the inherent nature of the Internet as an open global communications vehicle, we cannot guarantee that any information will be absolutely safe from intrusion by others, such as hackers, during transmission through the Internet or while stored on our systems or otherwise in our care.',
  },

  { h: 'Privacy Policies of Third Party Websites' },
  {
    p: 'This Privacy Policy only addresses the use and disclosure of personal information we collect from you. Other third-party websites that may be accessible or linked through the Platform have their own privacy policies and data collection, use, and disclosure practices. If you access any such website, we urge you to review its privacy policy. We are not responsible for the policies or practices of third parties, including those of any sites, apps or services not owned by us.',
  },

  { h: 'Children' },
  {
    p: 'We do not collect or maintain information from anyone known to be under the age of 13, and no part of the Platform or Services is designed to attract anyone under the age of 13. You must be over the age of 18 in order to sign up for the Services.',
  },

  { h: 'Accessing, Reviewing, Updating and Modifying Personal Information' },
  {
    p: 'If required in your jurisdiction, you have the right to access, review, update, and correct inaccuracies in your personal information in our custody and control, subject to certain exceptions prescribed by law. You may request access to, updates to, and corrections of inaccuracies in your personal information by e-mailing us as set forth under the “Contact Us” section below. We may request certain personal information for the purposes of verifying the identity of the individual seeking to access or update his/her personal information records.',
  },

  { h: 'Processing of Personal Information in the European Union' },
  {
    p: 'WorldQuant is what is known as a “data controller” for the purposes of the European data protection laws, including the General Data Protection Regulation (EU) 2016/679 (the “GDPR”). If we are processing your personal data in the context of the activities of our establishment in the European Union or the GDPR otherwise applies, these data protection laws may provide you with additional rights not specifically mentioned in this Privacy Policy, including the rights to object to marketing, to access data, or for data to be erased, corrected, used for only limited purposes, not used at all, or transferred to you or a third party. More specifically, you have the following rights:',
  },
  {
    ul: [
      'Right to be informed: The right to obtain information regarding the processing of your personal data;',
      'Right of subject access: The right to make a written request for details of personal information about you held by us and a copy of that personal data;',
      'Right to rectification: The right to have inaccurate or incomplete information about you rectified;',
      'Right to erasure (“right to be forgotten”): The right to have certain personal information about you erased. Please note that there may be circumstances where you ask us to erase your personal information but we are legally entitled or required to retain it;',
      'Right to object to, or request that we restrict, our processing: Again, there may be circumstances where you object to, or ask us to restrict, our processing of your personal information but we are legally entitled to refuse that request;',
      'Right to data portability: In some circumstances, the right to ask for personal information you have made available to us to be transferred to you or a third party in machine-readable formats where this is technically feasible. Please note that this right only applies to personal information which you have provided directly to us; and',
      'Right to withdraw: Please note, however, that we may still be entitled to process your personal information if we have another legitimate reason for doing so. For example, we may need to retain personal information to comply with a legal obligation.',
    ],
  },
  {
    p: 'These rights are not absolute: they do not always apply and exemptions may be engaged. We may, in response to a request, ask you to verify your identity and to provide information that helps us to understand your request better. If we do not comply with your request, we will explain why.',
  },
  {
    p: 'To exercise any of these rights, or if you have any other questions about our use of your information, please contact ' + SUPPORT_EMAIL + '.',
  },
  {
    p: 'You have a right to complain to the data protection regulator in the EU Member State where you live or work or where you think a breach of your personal information has taken place.',
  },

  { h: 'Processing of Personal Information of Citizens of Armenia' },
  {
    p: 'WorldQuant is what is known as a “data processor” for the purposes of Armenian data protection laws. If you are a citizen of Armenia and we are processing your personal data in the context of the activities of our establishment in Armenia, or Armenia data privacy law otherwise applies, you may have additional rights provided to you that are not specifically mentioned in this Privacy Policy. More specifically you may have the following rights:',
  },
  {
    ul: [
      'Right to be informed: The right to know what personal information we process about you and to whom your personal data may be transferred;',
      'Right of access: The right to be aware of and verify the lawfulness of the processing of your data;',
      'Right to rectification and to be forgotten: The right to require we rectify, block, or destroy your personal data;',
      'Right to decline: The right to withdraw your valid consent to the processing of your data if you find out the processing of your data violates applicable law or your basic rights and freedoms;',
      'Right to appeal actions or inaction of processor: Where you consider the processing of your personal data is carried out in violation of the requirements of the applicable legislation or otherwise violates your rights and freedoms, you shall have the right to appeal our actions or inaction before an authorized state body.',
    ],
  },
  {
    p: 'To exercise any of these rights, or if you have any other questions about our use of your personal information, please contact ' + SUPPORT_EMAIL + '.',
  },

  { h: 'Processing of Personal Information in China' },
  {
    p: 'The following notice is provided for citizens of the People’s Republic of China. The Personal Information Protection Law (PIPL) applies to the processing of personal information of natural persons within, and in certain circumstances outside of, the territory of the People’s Republic of China. If we are processing your personal data in the context of the activities of our establishment in China or the PIPL otherwise applies, these data protection laws may provide you with additional rights not specifically mentioned in this Privacy Policy, including the rights to restrict or refuse the processing of your personal data (unless otherwise required by laws and administrative regulations), consult, copy, correct, supplement or delete the data. Further, your rights may include requesting for us to explain our processing rules for your personal information and requesting the transfer your personal information to the personal information handler you designate when the legal conditions for such transfers are satisfied.',
  },
  {
    p: 'We are authorized to use the information you provide on an ongoing basis during your use of the Platform and/or Services, including the WorldQuant Brain Platform. Upon termination of your account, upon written request from you, we will cease to use such information and erase or anonymize your personal data, unless otherwise required by our data retention policies, laws and regulations.',
  },
  {
    p: 'With your explicit consent, which is provided by accepting the terms of this Privacy Policy, we may share your information within our organization, with our third party business partners, business associates, or subcontractors, and/or with other third parties (including, but not limited to: software service providers, background check vendors, email delivery platforms, and analytics providers) only for the purposes as stated in this Privacy Policy.',
  },
  {
    p: 'We take steps to safeguard your personal information. We will not transfer your personal data to any company, organization or individual other than WorldQuant and our affiliates and subsidiaries, except under the following circumstances:',
  },
  {
    ul: [
      'With your explicit authorization or consent (please see above section “How We Share Your Personal Information” for more information on how we may share your personal information once we obtain your explicit authorization or consent);',
      'To comply with laws and regulations, legal proceedings or mandatory governmental requirements or judicial decisions; or',
      'If we, or any of our affiliates and subsidiaries, is involved in a transaction of merger, division, liquidation, acquisition or sale of assets or business, your personal data may be transferred as part of the transaction. We shall seek to ensure the confidentiality of such data at the time of transfer and require the new company or organization holding your personal data to be bound by confidentiality obligations similar to what is included in this Privacy Policy. Otherwise, we will request such company or organization obtain your separate authorization or consent. If you would like to make a request and exercise your rights described above, please reach out to ' + SUPPORT_EMAIL + '.',
    ],
  },

  { h: 'Processing of Personal Data in Vietnam' },
  {
    p: 'The following notice is provided for citizens of the Socialist Republic of Vietnam. WorldQuant is what is known as a “data controller” or "data controlling and processing entity" for the purposes of the Vietnam data protection laws, including the Personal Data Protection Decree (the “PDPD”). If we are processing your personal data in the context of the activities of our establishment in Vietnam or the PDPD otherwise applies, these data protection laws may provide you with additional rights not specifically mentioned in this Privacy Policy.',
  },
  { p: 'More specifically, you have the following rights:' },
  {
    ul: [
      'Right to access: The right to make a written request to access to view, rectify your personal data held by us;',
      'Right to rectification: The right to request for rectification of inaccurate or incomplete personal data about you;',
      'Right to erasure: The right to have personal data about you erased. Please note that there may be circumstances where you ask us to erase your personal data but we are legally entitled or required to retain it;',
      'Right to object to, or request that we restrict, our processing: Again, there may be circumstances where you object to, or ask us to restrict, our processing of your personal data. Please note that there may be circumstances where you ask us to erase your personal data but we are legally entitled or required to retain it;',
      'Right to be provided with data: In some circumstances, the right to ask for personal data you have made available to us to be transferred to you or a third party delegated and authorized by you. Please note that this right only applies to personal data which you have provided directly to us; and',
      'Right to withdraw consent: The right to withdraw your consent for the processing of your personal data by us and ask for erasure of such personal data. Please note that there may be circumstances where you ask us to erase your personal data but we are legally entitled or required to retain it;',
    ],
  },
  {
    p: 'These rights are not absolute: they do not always apply and exemptions may be engaged. We may, in response to a request, ask you to verify your identity and to provide information that helps us to understand your request better. If we do not comply with your request, we will explain why.',
  },
  {
    p: 'To exercise any of these rights, or if you have any other questions about our use of your personal information, please contact ' + SUPPORT_EMAIL + '.',
  },
  {
    p: 'By accepting the terms of this Privacy Policy in connection with signing up for an account as a User of the Platform, you agree that your personal data will be collected and transferred to our establishment in the US. We may share your personal information within our organization, with our third party business partners, business associates, or subcontractors, and/or with other third parties (including, but not limited to: software service providers, background check vendors, email delivery platforms, and analytics providers) only for the purposes as stated in this Privacy Policy.',
  },

  { h: 'Notice to California Residents' },
  {
    p: 'The notice below is provided to California residents who are users of our Platform or the Services. Under the California Consumer Privacy Act as replaced by the California Privacy Rights Act (“CCPA”), such users qualify as “Consumers.” As described in this Privacy Policy in more detail, when using our Platform and/or Services, we may collect personal information, as defined under the CCPA, for the reasons set forth above.',
  },
  { p: 'In particular, we may collect the following categories of personal information from Consumers who are Users:' },
  {
    table: [
      ['Category', 'Examples of personal information we may collect'],
      ['A. Identifiers.', 'A real name, alias, postal address, email address, log-in information when you register on our Platform or other similar identifiers.'],
      ['B. Personal information categories listed in the California Customer Records statute (Cal. Civ. Code § 1798.80(e)).', 'A name, signature, address, telephone number, employment, employment history.'],
      ['C. Protected classification characteristics under California or federal law.', 'Demographic information including age and gender.'],
      ['D. Commercial information.', 'None.'],
      ['E. Biometric information.', 'None.'],
      ['F. Internet or other similar network activity.', 'Information on a Consumer\'s interaction with the Platform or Services.'],
      ['G. Non-precise Geolocation data.', 'Location of IP address, country/region of residence.'],
      ['H. Sensory data.', 'None.'],
      ['I. Professional or employment-related information.', 'Current or past job history.'],
      ['J. Non-public education information (per the Family Educational Rights and Privacy Act (20 U.S.C. Section 1232g, 34 C.F.R. Part 99)).', 'None.'],
      ['K. Inferences drawn from other personal information.', 'Profile reflecting a person\'s preferences, attitudes, intelligence, skills, abilities, interests and aptitudes as related to the application or recruitment process.'],
      ['L. Communications', 'Information you email, submit, or post. This may contain personal information about you such as personal identifiers and professional or employment history. Information from various sources including, but not limited to, social networks and forums.'],
    ],
  },
  { p: 'We may also collect the following categories of personal information from BRAIN Consultants:' },
  {
    table: [
      ['Category', 'Examples of personal information we may collect'],
      ['A. Identifiers.', 'None.'],
      ['B. Personal information categories listed in the California Customer Records statute (Cal. Civ. Code § 1798.80(e)).', 'Address history, identification documents such as driver’s license and passport, criminal history and responses to specific regulatory-related questions.'],
      ['C. Protected classification characteristics under California or federal law.', 'None.'],
      ['D. Commercial information.', 'None.'],
      ['E. Biometric information.', 'Facial recognition.'],
      ['F. Internet or other similar network activity.', 'None.'],
      ['G. Geolocation data.', 'None.'],
      ['H. Sensory data.', 'None.'],
      ['I. Professional or employment-related information.', 'Employment history (to the extent applicable), outside affiliations and outside business activities.'],
      ['J. Non-public education information (per the Family Educational Rights and Privacy Act (20 U.S.C. Section 1232g, 34 C.F.R. Part 99)).', 'None.'],
      ['K. Inferences drawn from other personal information.', 'None.'],
      ['L. Communications', 'None.'],
    ],
  },
  {
    p: 'We collect and use this personal information for the business and commercial purposes set out in the “How We Use Your Information” section above. We disclose this personal information to the categories of persons set out in the “How We Share Your Information” section above. For the criteria used to determine the period of time information will be retained, see the Data Retention section above.',
  },
  {
    p: 'We do not sell your personal information as that term is traditionally understood. However, some of our disclosures of personal information may be considered a “sale” or “share” as that term is defined under the CCPA. A “sale” is broadly defined under the CCPA to include a disclosure for something of value, and a “share” is broadly defined under the CPRA to include a disclosure for cross-context behavioral advertising. We may collect, share, or sell the following categories of personal information for commercial purposes: identifiers, characteristics, commercial or transactions information, internet activity, non-precise geolocation data, and inferences drawn. The categories of third parties to whom we may sell or share your personal information include, where applicable, vendors and other parties involved in cross-context behavioral advertising. We do not knowingly sell or share the personal information of minors under 16 years old who are California residents. For details on your rights regarding sales and shares, please see the Right to Opt-Out of Sales and Shares section below.',
  },
  {
    p: 'Some of the personal information we collect may be considered sensitive information under the CPRA. For example, your driver’s license or passport number and your biometric information. We collect, use, and disclose such sensitive personal information only for the permissible business purposes for sensitive personal information under the CCPA or without the purpose of inferring characteristics about consumers. We do not sell or share sensitive personal information.',
  },
  {
    p: 'Subject to certain limitations, under the CCPA, if you are a Consumer, you have the right to know certain details about our data practices. In particular, you may request the following from us:',
  },
  {
    ul: [
      'The categories of personal information we have collected about you;',
      'The categories of sources from which the personal information was collected;',
      'The categories of personal information about you we disclosed for a business purpose or sold or shared;',
      'The categories of persons to whom the personal information was disclosed for a business purpose or sold or shared;',
      'The business or commercial purpose for collecting or selling or sharing the personal information; and',
      'The specific pieces of personal information we have collected about you.',
    ],
  },
  { p: 'You also have the right to delete or correct the personal information we have collected from you.' },
  {
    p: 'If you would like to make a request and exercise your rights described above, please reach out to ' + SUPPORT_EMAIL + '. Please note these rights are subject to exceptions. If you have an account with us, we may require you to use the account to submit the request. In the request, please specify which right you are seeking to exercise and the scope of the request. We will confirm receipt of your request within 10 business days. We may require specific information from you to help us verify your identity and process your request. If we are unable to verify your identity, we may deny your request.',
  },
  { p: 'In addition, you have the following rights:' },
  {
    ul: [
      'Right to Opt-Out of Sales or Shares. To the extent we sell or share your personal information as those terms are defined under the CCPA, you have the right to opt-out of the sale or sharing of your personal information by us. You may exercise this right by emailing us at ' + SUPPORT_EMAIL + ' and specifying you wish to opt-out. You may also opt-out by turning on a recognized opt-out preference signal, such as Global Privacy Control, in your browser or extension. Please note that when you submit an opt-out through either method we do not know who you are within our systems, and your opt-out will apply only to information collected from tracking technologies on the specific browser from which you opt-out. If you delete or reset your cookies, or use a different browser or device, you will need to reconfigure your settings.',
      'Right to Non-Discrimination for the Exercise of Your Privacy Rights. You have the right not to receive discriminatory treatment by us for the exercise of your privacy rights conferred by the CCPA.',
      'Authorized Agent. You may designate an authorized agent to make a request under the CCPA on your behalf. Requests must be submitted through the designated methods listed above. Except for opt-out requests, we will require written proof of the agent’s permission to do so and may verify your identity directly.',
    ],
  },
  {
    p: 'Customers who are residents of California may request (i) a list of the categories of personal information (as that term is defined by Shine the Light) disclosed by us to third parties during the immediately preceding calendar year for those third parties’ own direct marketing purposes; and (ii) a list of the categories of third parties to whom we disclosed such information. To exercise a request, please write us at the address set out in “Contact Us” section below and specify that you are making a “California Shine the Light Request.” We may require additional information from you to allow us to verify your identity and are only required to respond to requests once during any calendar year.',
  },

  { h: 'Changes to this Privacy Policy' },
  {
    p: 'We reserve the right to change or update this Privacy Policy, or any other of our policies or practices, at any time, and will notify users of the Platform and/or Services by posting such changed or updated Privacy Policy on this page. Any changes or updates will be effective immediately upon posting to the Platform. We will notify you of material changes or updates to our Privacy Policy by additional means, such as posting a notice on the front page of the Platform and/or sending you an e-mail.',
  },

  { h: 'Contact Us' },
  {
    p: 'If you have any questions about, or issues accessing, this Privacy Policy, or our privacy related practices, you can contact us at ' + SUPPORT_EMAIL + ' or in writing sent to WorldQuant at Attn: General Counsel, WorldQuant, LLC, 1700 E. Putnam Avenue, Third Floor, Old Greenwich, CT 06870, with a copy to ' + SUPPORT_EMAIL + '.',
  },
];

export default function PrivacyPolicyPage() {
  return (
    <div className="min-h-[calc(100vh-56px)] bg-[#3a4150] px-2 pb-10 pt-2">
      <article className="mx-auto bg-white px-7 py-6 text-[14px] leading-[1.6] text-[#333333]">
        <h1 className="border-b border-[#e5e5e5] pb-3 text-[24px] font-normal text-[#222]">Privacy Policy</h1>
        <p className="mt-3 mb-6 text-[#555]">Updated and Effective Date: July 2, 2025</p>

        {BLOCKS.map((block, i) => {
          if ('h' in block) {
            return (
              <h2 key={i} className="mb-2 mt-6 font-semibold text-[#222]">
                {block.h}
              </h2>
            );
          }
          if ('p' in block) {
            return (
              <p key={i} className="mb-4">
                {block.p}
              </p>
            );
          }
          if ('ul' in block) {
            return (
              <ul key={i} className="mb-4 list-disc space-y-2 pl-6">
                {block.ul.map((item, j) => (
                  <li key={j}>{item}</li>
                ))}
              </ul>
            );
          }
          return (
            <div key={i} className="mb-4 overflow-x-auto">
              <table className="w-full border-collapse text-[13px]">
                <tbody>
                  {block.table.map((row, j) => (
                    <tr key={j} className="border-b border-[#e5e5e5] align-top">
                      {row.map((cell, k) => (
                        <td
                          key={k}
                          className={`px-3 py-2 ${j === 0 ? 'bg-[#f5f5f5] font-semibold' : ''} ${k === 0 ? 'w-1/3' : ''}`}
                        >
                          {cell}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          );
        })}
      </article>
    </div>
  );
}
