/** @odoo-module **/
const CYLLO_ACCENT = "#9ea600";
const cell = (content, style = "padding:16px 22px;font-size:14px;color:#343a40") => `<td style="${style}">${content}</td>`;
const row = (...cells) => `<tr>${cells.join("")}</tr>`;
const table = (content) => `<table class="cy-block" width="100%" cellpadding="0" cellspacing="0" border="0">${content}</table>`;
const block = (id, label, icon, category, content) => ({ id, label, icon, category, html: table(content) });
const heading = (text, size = 20) => row(cell(`<strong>${text}</strong>`, `padding:20px 22px;font-size:${size}px;color:#29313d`));
const paragraph = (text) => row(cell(text, "padding:8px 22px;font-size:14px;line-height:1.6;color:#4c5360"));
const linkButton = (text = "Learn more") => row(cell(`<a href="#" target="_blank" rel="noopener noreferrer" style="display:inline-block;padding:11px 20px;background:${CYLLO_ACCENT};border:1px solid ${CYLLO_ACCENT};color:#fff;text-decoration:none;border-radius:4px">${text}</a>`, "padding:16px 22px;text-align:center"));

export const EMAIL_BLOCKS = [
  block("header", "Header", "ri-layout-top-line", "Headers", row(cell("Company name", `padding:24px;background:${CYLLO_ACCENT};color:#fff;font-size:22px;text-align:center`))),
  block("header_left_logo", "Left Logo", "ri-align-left", "Headers", row(cell("<strong>◈ Your logo</strong>", "padding:18px 22px;text-align:left"), cell("<a href=\"#\">Social</a>", "padding:18px 22px;text-align:right"))),
  block("header_left_text", "Left Text", "ri-text", "Headers", row(cell("<strong>Company name</strong><br/>A short welcome message", "padding:18px 22px"), cell("<a href=\"#\">Social</a>", "padding:18px 22px;text-align:right"))),
  block("header_centered_logo", "Centered Logo", "ri-focus-3-line", "Headers", row(cell("◈ <strong>Your logo</strong>", "padding:24px;text-align:center;font-size:20px"))),
  block("header_cover", "Cover", "ri-image-2-line", "Headers", row(cell("<div style=\"padding:40px 16px;background:#e9edf0;text-align:center\"><strong style=\"font-size:22px\">Your cover headline</strong><br/>Add a short introduction</div>", "padding:0;text-align:center"))),
  block("header_view_online", "View Online", "ri-external-link-line", "Headers", row(cell("Having trouble viewing this email? <a href=\"#\">View it online</a>", "padding:10px;text-align:center;background:#f4f5f6;font-size:11px;color:#777"))),
  block("title", "Title", "ri-heading", "Body", heading("Your headline")),
  block("text", "Text", "ri-text", "Body", paragraph("Write your message here. Add a personal introduction or share the details your readers need.")),
  block("comparisons", "Comparisons", "ri-scales-3-line", "Body", row(cell("<strong>Option A</strong><br/>Describe the first option", "padding:18px;background:#f5f6f8;font-size:14px"), cell("<strong>Option B</strong><br/>Describe the second option", "padding:18px;background:#eef3f2;font-size:14px"))),
  block("big_boxes", "Big Boxes", "ri-layout-grid-line", "Body", row(cell("<strong>01</strong><br/>A key benefit or message", "padding:24px;background:#f1f4f7;text-align:center"), cell("<strong>02</strong><br/>Another reason to take action", "padding:24px;background:#e8efed;text-align:center"))),
  block("columns", "Columns", "ri-layout-column-line", "Body", row(cell("<strong>Column one</strong><br/>Add a short description.", "padding:18px;font-size:14px"), cell("<strong>Column two</strong><br/>Add a short description.", "padding:18px;font-size:14px"))),
  block("image_text", "Image - Text", "ri-layout-left-line", "Body", row(cell("<div style=\"height:90px;background:#e9edf0;text-align:center;line-height:90px;color:#74808b\">Image</div>", "width:42%;padding:12px"), cell("<strong>Story title</strong><br/>Pair an image with a short description.", "padding:16px;font-size:14px"))),
  block("text_image", "Text - Image", "ri-text-wrap", "Body", row(cell("<strong>Story title</strong><br/>Share a few words alongside your image.", "padding:16px;font-size:14px"), cell("<div style=\"height:90px;background:#e9edf0;text-align:center;line-height:90px;color:#74808b\">Image</div>", "width:42%;padding:12px"))),
  block("picture", "Picture", "ri-image-line", "Body", row(cell("<div style=\"height:150px;background:#e9edf0;text-align:center;line-height:150px;color:#74808b\">Replace with your image</div>", "padding:14px;text-align:center"))),
  block("features", "Features", "ri-sparkling-line", "Body", row(cell("✦ <strong>Feature one</strong><br/>A benefit your customers will love.", "padding:15px;font-size:13px"), cell("✦ <strong>Feature two</strong><br/>Another reason to choose you.", "padding:15px;font-size:13px"), cell("✦ <strong>Feature three</strong><br/>Make your offer stand out.", "padding:15px;font-size:13px"))),
  block("numbers", "Numbers", "ri-bar-chart-grouped-line", "Body", row(cell(`<strong style="font-size:26px;color:${CYLLO_ACCENT}">98%</strong><br/>Customer satisfaction`, "padding:18px;text-align:center"), cell(`<strong style="font-size:26px;color:${CYLLO_ACCENT}">24/7</strong><br/>Here when you need us`, "padding:18px;text-align:center"))),
  block("masonry", "Masonry", "ri-layout-masonry-line", "Body", row(cell("<div style=\"height:105px;background:#e9edf0;text-align:center;line-height:105px\">Image</div><br/><strong>Featured story</strong>", "width:50%;padding:10px"), cell("<strong>More to explore</strong><br/>Add supporting text here.", "width:50%;padding:14px"))),
  block("media_list", "Media List", "ri-list-check-3", "Body", row(cell("<div style=\"height:70px;background:#e9edf0;text-align:center;line-height:70px\">Image</div>", "width:28%;padding:10px"), cell("<strong>Media item</strong><br/>A concise description of this item.", "padding:12px"))),
  block("showcase", "Showcase", "ri-gallery-line", "Body", heading("Made for you", 24) + paragraph("Showcase a product, service, or story with a bold introduction.") + linkButton("Discover more")),
  block("team", "Team", "ri-team-line", "Marketing Content", row(cell("<strong>Meet our team</strong><br/>Introduce the people behind your business.", "padding:18px;text-align:center"), cell("<strong>Your people</strong><br/>Add a team photo or profile.", "padding:18px;text-align:center"))),
  block("call_to_action", "Call to Action", "ri-megaphone-line", "Marketing Content", heading("Ready to get started?", 21) + paragraph("Give your audience one clear next step.") + linkButton("Get started")),
  block("references", "References", "ri-chat-quote-line", "Marketing Content", paragraph("“A great experience from beginning to end.”") + row(cell("<strong>Customer name</strong><br/>Company", "padding:4px 22px 18px;font-size:12px;color:#737b86"))),
  block("promo_code", "Promo Code", "ri-coupon-3-line", "Marketing Content", heading("A little something for you", 19) + row(cell("Use code <strong style=\"font-size:20px;letter-spacing:2px\">SAVE20</strong> at checkout", "padding:16px;text-align:center;background:#f4f5ee")) + linkButton("Shop now")),
  block("discount", "Discount Offer", "ri-price-tag-3-line", "Marketing Content", row(cell(`<strong style="font-size:24px;color:${CYLLO_ACCENT}">20% OFF</strong><br/>Your next order`, "padding:20px;text-align:center;background:#f4f5ee")) + linkButton("Claim your offer")),
  block("event", "Event", "ri-calendar-event-line", "Marketing Content", heading("You're invited", 21) + paragraph("<strong>Event name</strong><br/>Thursday, 6:00 PM · Your location" ) + linkButton("Reserve your spot")),
  block("items", "Items", "ri-shopping-bag-3-line", "Marketing Content", row(...[1, 2, 3].map((itemNumber) => cell(`<div style=\"height:65px;background:#edf0f2;text-align:center;line-height:65px\">Item ${itemNumber}</div><br/><strong>Product name</strong><br/>$24.00`, "padding:8px;text-align:center;font-size:12px")))),
  block("features_grid", "Features Grid", "ri-function-line", "Marketing Content", row(cell("<strong>✦ Feature one</strong><br/>Short supporting detail.", "padding:14px;font-size:13px"), cell("<strong>✦ Feature two</strong><br/>Short supporting detail.", "padding:14px;font-size:13px")) + row(cell("<strong>✦ Feature three</strong><br/>Short supporting detail.", "padding:14px;font-size:13px"), cell("<strong>✦ Feature four</strong><br/>Short supporting detail.", "padding:14px;font-size:13px"))),
  block("alert", "Alert", "ri-information-line", "Inner Content", row(cell("<strong>Good to know</strong><br/>Add an important update or announcement.", "padding:16px;background:#eef4f8;border-left:4px solid #628da8"))),
  block("rating", "Rating", "ri-star-line", "Inner Content", row(cell("<span style=\"color:#e6a83c;font-size:22px\">★★★★★</span><br/><strong>Rated 5 out of 5</strong>", "padding:18px;text-align:center"))),
  block("blockquote", "Blockquote", "ri-double-quotes-l", "Inner Content", row(cell("“Add a memorable quote or customer testimonial here.”", `padding:20px 24px;border-left:3px solid ${CYLLO_ACCENT};font-size:16px;font-style:italic;color:#555`))),
  block("divider", "Separator", "ri-separator", "Inner Content", row(cell("<hr style=\"border:0;border-top:1px solid #dfe2e6;margin:0\"/>", "padding:12px 22px"))),
  block("text_highlight", "Text Highlight", "ri-mark-pen-line", "Inner Content", row(cell("<span style=\"padding:3px 6px;background:#fff1b8\">Highlight an important phrase</span> in your message.", "padding:16px 22px;font-size:14px"))),
  block("footer_center", "Footer Center", "ri-layout-bottom-line", "Footers", row(cell("<strong>Company name</strong><br/>123 Main Street · Your City<br/><a href=\"#\">Unsubscribe</a>", "padding:20px;background:#f3f4f5;text-align:center;font-size:12px;line-height:1.8;color:#737b86"))),
  block("footer_left", "Footer Left", "ri-layout-bottom-line", "Footers", row(cell("<strong>Company name</strong><br/>123 Main Street · Your City<br/><a href=\"#\">Unsubscribe</a>", "padding:20px;background:#f3f4f5;text-align:left;font-size:12px;line-height:1.8;color:#737b86"))),
  block("button", "Button", "ri-cursor-line", "Body", linkButton("Click here")),
  block("footer", "Footer", "ri-layout-bottom-line", "Footers", row(cell("Company address · Unsubscribe", "padding:16px;font-size:12px;color:#888;text-align:center"))),
];

export const EMAIL_BLOCK_CATEGORIES = ["Headers", "Body", "Marketing Content", "Inner Content", "Footers"];

export const EMAIL_STARTER_DESIGNS = [
  {
    id: "plain_text", name: "Plain Text", description: "A simple, personal text-first email.", icon: "ri-file-text-line",
    body: `<div class="cy-email" style="max-width:600px;margin:0 auto;background:#fff;font-family:Arial,sans-serif;color:#343a40"><table class="cy-block" width="100%" cellpadding="0" cellspacing="0"><tr><td style="padding:28px 24px;font-size:15px;line-height:1.7">Hello,<br/><br/>Write your message here. Keep it personal and clear.<br/><br/>Best regards,<br/>Your team</td></tr></table></div>`,
  },
  {
    id: "start_from_scratch", name: "Start From Scratch", description: "Begin with a blank, flexible layout.", icon: "ri-layout-line",
    body: `<div class="cy-email" style="max-width:600px;margin:0 auto;background:#fff;font-family:Arial,sans-serif"></div>`,
  },
  {
    id: "welcome_message", name: "Welcome Message", description: "Welcome new customers to your community.", icon: "ri-hand-heart-line",
    body: `<div class="cy-email" style="max-width:600px;margin:0 auto;background:#fff;font-family:Arial,sans-serif;color:#343a40"><table class="cy-block" width="100%" cellpadding="0" cellspacing="0"><tr><td style="padding:26px;text-align:center;color:${CYLLO_ACCENT};font-size:20px;font-weight:bold">Your Company</td></tr></table><table class="cy-block" width="100%" cellpadding="0" cellspacing="0"><tr><td style="padding:20px 24px;font-size:24px;font-weight:bold">Welcome aboard!</td></tr><tr><td style="padding:4px 24px 20px;font-size:14px;line-height:1.7">We're glad you're here. Get started by exploring what we have made for you.</td></tr><tr><td style="padding:10px 24px 28px;text-align:center"><a href="#" style="display:inline-block;padding:12px 22px;background:${CYLLO_ACCENT};border:1px solid ${CYLLO_ACCENT};color:#fff;text-decoration:none;border-radius:4px">Get started</a></td></tr></table><table class="cy-block" width="100%" cellpadding="0" cellspacing="0"><tr><td style="padding:16px;background:#f3f4f5;text-align:center;font-size:12px;color:#777">Your Company · Unsubscribe</td></tr></table></div>`,
  },
];
export const EMAIL_THEMES = [
  { id: "plain", label: "Plain", style: "max-width:600px;margin:0 auto;background:#ffffff;font-family:Arial,sans-serif" },
  { id: "soft", label: "Soft grey", style: "max-width:600px;margin:0 auto;background:#f4f4f7;font-family:Helvetica,Arial,sans-serif" },
  { id: "serif", label: "Serif", style: "max-width:600px;margin:0 auto;background:#ffffff;font-family:Georgia,serif" },
];
