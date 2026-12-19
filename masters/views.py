import uuid
import os
import re
import json
import logging
from decimal import Decimal, InvalidOperation

from django.http import JsonResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.db import transaction, DatabaseError
from django.conf import settings
from django.urls import reverse
from django.utils.text import slugify

from rose_and_roots.access_control import no_direct_access
from accounts.models import *
from store.models import *
from masters.models import *
from rose_and_roots.encryption import *

from django.core.paginator import Paginator
from django.db.models import Q, Avg
from django.db import IntegrityError

# views.py
from django.contrib.auth import logout

from django.core.mail import send_mail, BadHeaderError
from django.views.decorators.csrf import csrf_protect
from django.core.validators import validate_email
from django.core.exceptions import ValidationError
from masters.models import *
from django.views.decorators.http import require_POST

from django.shortcuts import get_object_or_404

logger = logging.getLogger(__name__)

def about_us(request):
    return render(request, 'about_us.html')

def contact_us(request):
    """Contact Us page view"""
    return render(request, 'contact_us.html')

@csrf_protect
def send_contact_email(request):
    """Handle contact form submission with enhanced security"""
    if request.method != 'POST':
        return JsonResponse({'success': False, 'message': 'Invalid request method.'})
    
    try:
        # Get and sanitize form data
        name = request.POST.get('name', '').strip()
        email = request.POST.get('email', '').strip()
        phone = request.POST.get('phone', '').strip()
        subject = request.POST.get('subject', '').strip()
        order_id = request.POST.get('order_id', '').strip()
        message = request.POST.get('message', '').strip()
        
        # Validate required fields
        if not name or not email or not message or not subject:
            return JsonResponse({
                'success': False,
                'message': 'Please fill in all required fields.'
            })
        
        # Validate name (only letters and spaces, 2-50 chars)
        if not re.match(r'^[A-Za-z\s]{2,50}$', name):
            return JsonResponse({
                'success': False,
                'message': 'Please enter a valid name (2-50 characters, letters only).'
            })
        
        # Validate email
        try:
            validate_email(email)
        except ValidationError:
            return JsonResponse({
                'success': False,
                'message': 'Please enter a valid email address.'
            })
        
        # Validate phone if provided
        if phone and not re.match(r'^[0-9+\-\s]{10,15}$', phone):
            return JsonResponse({
                'success': False,
                'message': 'Please enter a valid phone number.'
            })
        
        # Validate message length
        if len(message) < 10:
            return JsonResponse({
                'success': False,
                'message': 'Message must be at least 10 characters long.'
            })
        
        if len(message) > 1000:
            return JsonResponse({
                'success': False,
                'message': 'Message cannot exceed 1000 characters.'
            })
        
        # Sanitize inputs to prevent XSS
        name = re.sub(r'[<>]', '', name)
        email = re.sub(r'[<>]', '', email)
        phone = re.sub(r'[<>]', '', phone)
        subject = re.sub(r'[<>]', '', subject)
        order_id = re.sub(r'[<>]', '', order_id)
        message = re.sub(r'[<>]', '', message)
        
        # ========== SAVE CONTACT INQUIRY ==========
        try:
            from masters.models import ContactInquiry
            
            ContactInquiry.objects.create(
                name=name,
                email=email,
                phone=phone or None,
                subject=subject,
                message=message,
                inquiry_type='general',
                user=request.user if request.user.is_authenticated else None
            )
            logger.info(f"Contact inquiry saved for {email}")
            
        except ImportError:
            # Model not available yet
            logger.warning("ContactInquiry model not available")
        except Exception as db_error:
            logger.error(f"Failed to save contact inquiry: {db_error}")
            # Don't fail the form submission if DB save fails
        # ===========================================================
        
        # Prepare email content with HTML support
        email_subject = f"[LittleCraftOne] {subject} - from {name}"
        
        email_html = f"""
        <!DOCTYPE html>
        <html>
        <head>
            <style>
                body {{ font-family: Arial, sans-serif; line-height: 1.6; color: #333; }}
                .container {{ max-width: 600px; margin: 0 auto; padding: 20px; }}
                .header {{ background: linear-gradient(135deg, #8c0d4f, #a3125c); color: white; padding: 20px; text-align: center; border-radius: 10px 10px 0 0; }}
                .content {{ background: #fef5f8; padding: 30px; border-radius: 0 0 10px 10px; }}
                .field {{ margin-bottom: 15px; }}
                .label {{ font-weight: bold; color: #8c0d4f; }}
                .message {{ background: white; padding: 15px; border-radius: 8px; margin-top: 10px; }}
                .footer {{ text-align: center; padding: 20px; color: #666; font-size: 12px; }}
            </style>
        </head>
        <body>
            <div class="container">
                <div class="header">
                    <h2>✨ New Contact Form Submission ✨</h2>
                </div>
                <div class="content">
                    <div class="field">
                        <span class="label">👤 Name:</span> {name}
                    </div>
                    <div class="field">
                        <span class="label">📧 Email:</span> {email}
                    </div>
                    <div class="field">
                        <span class="label">📞 Phone:</span> {phone if phone else 'Not provided'}
                    </div>
                    <div class="field">
                        <span class="label">📋 Subject:</span> {subject}
                    </div>
                    <div class="field">
                        <span class="label">🆔 Order ID:</span> {order_id if order_id else 'Not provided'}
                    </div>
                    <div class="field">
                        <span class="label">💬 Message:</span>
                        <div class="message">
                            {message.replace(chr(10), '<br>')}
                        </div>
                    </div>
                </div>
                <div class="footer">
                    <p>This message was sent from the LittleCraftOne contact form.</p>
                    <p>✨ Crafting Your Curiosity ✨</p>
                </div>
            </div>
        </body>
        </html>
        """
        
        email_text = f"""
        New Contact Form Submission
        
        Name: {name}
        Email: {email}
        Phone: {phone if phone else 'Not provided'}
        Subject: {subject}
        Order ID: {order_id if order_id else 'Not provided'}
        
        Message:
        {message}
        
        ---
        This message was sent from the LittleCraftOne contact form.
        """
        
        # Send email to admin
        try:
            send_mail(
                subject=email_subject,
                message=email_text,
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=['littlecraftone.support@gmail.com'],
                html_message=email_html,
                fail_silently=False,
            )
        except BadHeaderError:
            return JsonResponse({
                'success': False,
                'message': 'Invalid header found.'
            })
        except Exception as e:
            logger.error(f"Email sending error: {str(e)}")
            return JsonResponse({
                'success': False,
                'message': 'Unable to send message. Please try again or contact us on WhatsApp.'
            })
        
        # Send auto-reply to customer
        auto_reply_html = f"""
        <!DOCTYPE html>
        <html>
        <head>
            <style>
                body {{ font-family: Arial, sans-serif; line-height: 1.6; color: #333; }}
                .container {{ max-width: 600px; margin: 0 auto; padding: 20px; }}
                .header {{ background: linear-gradient(135deg, #8c0d4f, #a3125c); color: white; padding: 20px; text-align: center; border-radius: 10px 10px 0 0; }}
                .content {{ background: #fef5f8; padding: 30px; border-radius: 0 0 10px 10px; }}
                .footer {{ text-align: center; padding: 20px; color: #666; font-size: 12px; }}
                .highlight {{ color: #8c0d4f; font-weight: bold; }}
                
                html {{
                    scroll-behavior: smooth;
                }}
            </style>
        </head>
        <body>
            <div class="container">
                <div class="header">
                    <h2>✨ Thank You for Reaching Out! ✨</h2>
                </div>
                <div class="content">
                    <p>Dear <strong>{name}</strong>,</p>
                    <p>Thank you for contacting <span class="highlight">LittleCraftOne</span>! We have received your message and will get back to you within <strong>24 hours</strong>.</p>
                    
                    <p><strong>Here's a summary of your inquiry:</strong></p>
                    <ul>
                        <li><strong>Subject:</strong> {subject}</li>
                        <li><strong>Message:</strong> {message[:100]}{'...' if len(message) > 100 else ''}</li>
                    </ul>
                    
                    <p>For urgent matters, please feel free to WhatsApp us at <strong>+91 88054 33102</strong> for a quicker response.</p>
                    
                    <p>In the meantime, you can:</p>
                    <ul>
                        <li>📦 Check our <a href="http://168.144.184.87/shop/">Shop</a> for more beautiful creations</li>
                        <li>✨ Follow us on <a href="https://instagram.com/littlecraftone">Instagram</a> for daily inspiration</li>
                        <li>💬 Read our <a href="http://168.144.184.87/contact-us/#faq-section">FAQ</a> for quick answers</li>
                    </ul>
                    
                    <p>We look forward to connecting with you!</p>
                    
                    <p>Warm regards,<br>
                    <strong>LittleCraftOne Team</strong><br>
                    ✿ Crafting Your Curiosity ✿</p>
                </div>
                <div class="footer">
                    <p>This is an automated response. Please do not reply to this email.</p>
                </div>
            </div>
        </body>
        </html>
        """
        
        try:
            send_mail(
                subject="Thank you for contacting LittleCraftOne! ✨",
                message=f"Thank you for contacting LittleCraftOne! We'll get back to you within 24 hours.\n\nYour message: {message[:100]}",
                from_email=settings.DEFAULT_FROM_EMAIL,
                recipient_list=[email],
                html_message=auto_reply_html,
                fail_silently=True,  # Don't fail if auto-reply fails
            )
        except Exception as e:
            logger.warning(f"Auto-reply failed: {str(e)}")
        
        return JsonResponse({
            'success': True,
            'message': 'Thank you for reaching out! We\'ll get back to you within 24 hours. Check your email for confirmation.'
        })
        
    except Exception as e:
        logger.error(f"Contact form error: {str(e)}")
        return JsonResponse({
            'success': False,
            'message': 'Something went wrong. Please try again or contact us on WhatsApp.'
        })

@no_direct_access
@login_required
def admin_dashboard(request):
    try:
        if not request.user.is_authenticated:
            messages.error(request, 'Please login to access the dashboard.')
            return redirect('/')
        
        if request.user.role_id != 1:
            messages.error(request, 'You do not have permission to access this page.')
            return redirect('/')
        
        from django.utils import timezone
        from datetime import timedelta
        from django.db.models import Count, Sum, Q
        
        # ===== QUICK STATS =====
        total_users = CustomUser.objects.count()
        total_orders = Order.objects.count()
        total_products = Bouquet.objects.filter(is_active=1).count()
        
        # ===== RECENT INQUIRIES =====
        recent_inquiries = []
        total_inquiries = 0
        total_pending_inquiries = 0

        try:
            from masters.models import ContactInquiry
            recent_inquiries = ContactInquiry.objects.order_by('-created_at')[:5]
            total_inquiries = ContactInquiry.objects.count()
            total_pending_inquiries = ContactInquiry.objects.filter(is_resolved=False).count()
            
            # Add encrypted IDs to recent inquiries
            for inquiry in recent_inquiries:
                inquiry.encrypted_id = enc(str(inquiry.id))
                
        except ImportError:
            logger.warning("ContactInquiry model not available")
        except Exception as e:
            logger.warning(f"Error fetching inquiries: {e}")
        
        total_reviews = Review.objects.count()
        total_categories = parameter_master.objects.filter(
            parameter_name='Product Categories', 
            isactive=1
        ).count()
        total_occasions = Occasion.objects.filter(is_active=1).count()
        
        # Order stats by status
        pending_orders = Order.objects.filter(status='pending').count()
        processing_orders = Order.objects.filter(status='processing').count()
        delivered_orders = Order.objects.filter(status='delivered').count()
        cancelled_orders = Order.objects.filter(status='cancelled').count()
        
        # Revenue stats
        total_revenue = Order.objects.aggregate(total=Sum('total'))['total'] or 0
        this_month = timezone.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        monthly_revenue = Order.objects.filter(order_date__gte=this_month).aggregate(total=Sum('total'))['total'] or 0
        monthly_orders = Order.objects.filter(order_date__gte=this_month).count()
        
        # ===== RECENT ORDERS =====
        recent_orders = Order.objects.select_related('user').order_by('-order_date')[:8]
        for order in recent_orders:
            order.encrypted_id = enc(str(order.id))
        
        # ===== RECENT USERS =====
        recent_users = CustomUser.objects.order_by('-date_joined')[:6]
        
        # ===== POPULAR PRODUCTS (by reviews) =====
        popular_products = Bouquet.objects.filter(is_active=1).annotate(
            review_count=Count('reviews')
        ).order_by('-review_count')[:6]
        
        for product in popular_products:
            product.encrypted_id = enc(str(product.id))
            primary_image = product.images.filter(is_active=1).first()
            product.primary_image = primary_image.image_path if primary_image else None
            product.avg_rating = product.reviews.aggregate(avg=Avg('rating'))['avg'] or 0
        
        # ===== LOW STOCK / INACTIVE PRODUCTS =====
        inactive_products = Bouquet.objects.filter(is_active=0).count()
        
        # ===== CHART DATA - Last 7 days orders =====
        last_7_days = []
        orders_last_7_days = []
        for i in range(6, -1, -1):
            date = timezone.now().date() - timedelta(days=i)
            count = Order.objects.filter(order_date__date=date).count()
            last_7_days.append(date.strftime('%a'))
            orders_last_7_days.append(count)
        
        context = {
            "page_title": "Admin Dashboard",
            "user": request.user,
            
            # Quick Stats
            "total_users": total_users,
            "total_orders": total_orders,
            "total_products": total_products,
            "total_inquiries": total_inquiries,
            "total_pending_inquiries": total_pending_inquiries,
            "total_reviews": total_reviews,
            "total_categories": total_categories,
            "total_occasions": total_occasions,
            
            # Order Stats
            "pending_orders": pending_orders,
            "processing_orders": processing_orders,
            "delivered_orders": delivered_orders,
            "cancelled_orders": cancelled_orders,
            
            # Revenue
            "total_revenue": total_revenue,
            "monthly_revenue": monthly_revenue,
            "monthly_orders": monthly_orders,
            
            # Recent Data
            "recent_orders": recent_orders,
            "recent_users": recent_users,
            "recent_inquiries": recent_inquiries,
            
            # Products
            "popular_products": popular_products,
            "inactive_products": inactive_products,
            
            # Chart Data
            "chart_labels": last_7_days,
            "chart_data": orders_last_7_days,
            "MEDIA_URL": settings.MEDIA_URL,
        }

        return render(request, "masters/admin_dashboard.html", context)

    except Exception as e:
        logger.exception("Unexpected error in admin_dashboard")
        messages.error(request, "Something went wrong.")
        return redirect('login')

# accounts/views.py or masters/views.py

@no_direct_access
@login_required
def dashboard(request):
    try:
        if not request.user.is_authenticated:
            messages.error(request, 'Please login to access the dashboard.')
            return redirect('/')
        
        if request.user.role_id != 2:
            messages.error(request, 'You do not have permission to access this page.')
            return redirect('/')
        
        user = request.user
        
        # Get or create profile
        profile, created = UserProfile.objects.get_or_create(user=user)
        
        # ===== QUICK STATS (from existing tables) =====
        
        # 1. Cart Items Count
        cart_items_count = CartItem.objects.filter(
            cart__user=user
        ).count() if Cart.objects.filter(user=user).exists() else 0
        
        # 2. Products Browsed Count (if RecentlyViewed exists)
        recently_viewed_count = 0
        recently_viewed = []
        try:
            from masters.models import RecentlyViewed
            recently_viewed_count = RecentlyViewed.objects.filter(user=user).count()
            recent_views = RecentlyViewed.objects.filter(user=user).select_related('bouquet').order_by('-viewed_at')[:6]
            for view in recent_views:
                view.bouquet.encrypted_id = enc(str(view.bouquet.id))
                primary_image = view.bouquet.images.filter(is_active=1).first()
                view.bouquet.primary_image = primary_image.image_path if primary_image else None
                recently_viewed.append(view.bouquet)
        except ImportError:
            pass
        
        # 3. Reviews Count (from product_reviews table)
        reviews_count = Review.objects.filter(user=user).count()
        
        # 4. Inquiries Count (if ContactInquiry exists)
        inquiries_count = 0
        try:
            from masters.models import ContactInquiry
            inquiries_count = ContactInquiry.objects.filter(user=user).count()
        except ImportError:
            pass
        
        # ===== PROFILE COMPLETION =====
        profile_completion = profile.get_completion_percentage()
        missing_fields = profile.get_missing_fields()
        missing_count = len(missing_fields)
        
        # ===== POPULAR CATEGORIES (from parameter_master) =====
        categories = parameter_master.objects.filter(
            parameter_name='Product Categories',
            isactive=1
        ).order_by('parameter_value')[:6]
        
        for category in categories:
            category.encrypted_id = enc(str(category.parameter_id))
            category.product_count = Bouquet.objects.filter(
                category_id=category.parameter_id, 
                is_active=1
            ).count()
        
        # ===== OCCASIONS (from occasion table) =====
        occasions = Occasion.objects.filter(is_active=1).order_by('name')[:6]
        for occasion in occasions:
            occasion.encrypted_id = enc(str(occasion.id))
        
        # ===== MY RECENT REVIEWS (from product_reviews) =====
        recent_reviews = Review.objects.filter(user=user).select_related('bouquet').order_by('-created_at')[:3]
        for review in recent_reviews:
            review.bouquet.encrypted_id = enc(str(review.bouquet.id))
        
        # ===== FEATURED PRODUCTS (from bouquet table) =====
        featured_products = Bouquet.objects.filter(
            is_active=1, 
            is_featured=1
        ).prefetch_related('images')[:4]
        
        for product in featured_products:
            product.encrypted_id = enc(str(product.id))
            primary_image = product.images.filter(is_active=1).first()
            product.primary_image = primary_image.image_path if primary_image else None
            product.category_name = product.category.parameter_value if product.category else ''
        
        # ===== ADMIN WHATSAPP =====
        admin_user = CustomUser.objects.filter(role_id=1, is_active=True).first()
        admin_whatsapp = admin_user.phone if admin_user else '918805433102'

        whatsapp_message = (
            "Hello! \n\n"
            "I came across LittleCraftOne and would love to explore your handmade creations. "
            "I would like to know more about available designs, pricing, and ordering.\n\n"
            "Looking forward to hearing from you!\n"
            "Thank you! "
        )
        
        context = {
            "page_title": "Dashboard",
            "user": user,
            "profile": profile,
            
            # Quick Stats
            "cart_items_count": cart_items_count,
            "recently_viewed_count": recently_viewed_count,
            "reviews_count": reviews_count,
            "inquiries_count": inquiries_count,
            
            # Profile
            "profile_completion": profile_completion,
            "missing_fields": missing_fields,
            "missing_count": missing_count,
            "member_since": user.date_joined,
            
            # Content Sections
            "recently_viewed": recently_viewed,
            "categories": categories,
            "occasions": occasions,
            "recent_reviews": recent_reviews,
            "featured_products": featured_products,
            
            # Contact
            "admin_whatsapp": admin_whatsapp,
            "MEDIA_URL": settings.MEDIA_URL,
            "whatsapp_message": whatsapp_message,
        }

        return render(request, "masters/dashboard.html", context)

    except Exception as e:
        logger.exception("Unexpected error in dashboard")
        messages.error(request, "Something went wrong.")
        return render(request, "masters/dashboard.html", {
            "page_title": "Dashboard",
            "user": request.user,
        })    

@no_direct_access
@login_required
@transaction.atomic
def add_bouquet(request):
    """
    Add new bouquet with images and occasions
    Only accessible to Admin (role_id=1)
    """
    try:
        if not request.user.is_authenticated:
            messages.error(request, 'Please login to access the dashboard.')
            return redirect('/')
        
        if not request.session.session_key:
            messages.error(request, 'Your session has expired. Please login again.')
            return redirect('/')
        
        if request.user.role_id != 1:
            messages.error(request, 'You do not have permission to access this page.')
            return redirect('/')
        
        # GET request - display form
        if request.method == 'GET':
            # Get all active occasions for selection
            occasions = Occasion.objects.filter(is_active=1).order_by('name')
            
            # Get all active vendors
            vendors = Vendor.objects.filter(is_active=1).order_by('vendor_name')
            
            # Get all product categories from parameter_master
            categories = parameter_master.objects.filter(
                parameter_name='Product Categories',
                isactive=1
            ).order_by('parameter_value')
            
            # Create a list with encrypted IDs
            encrypted_categories = []
            for category in categories:
                encrypted_id = enc(str(category.parameter_id))
                if encrypted_id:
                    encrypted_categories.append({
                        'encrypted_id': encrypted_id,
                        'value': category.parameter_value,
                    })
            
            context = {
                'occasions': occasions,
                'vendors': vendors,
                'selected_occasions': [],  # Empty list for new form
                'categories': encrypted_categories,
            }
            return render(request, 'masters/add_bouquet.html', context)
        
        if request.method == 'POST':
            
            # Get form data
            bouquet_name = request.POST.get('bouquet_name', '').strip()
            short_description = request.POST.get('short_description', '').strip()
            description = request.POST.get('description', '').strip()
            delivery_info = request.POST.get('delivery_info', '').strip()
            instruction_text = request.POST.get('instruction_text', '').strip()
            price = request.POST.get('price', 0)
            discount = request.POST.get('discount', 0)
            vendor_id = request.POST.get('vendor')
            
            # Get and decrypt category ID
            encrypted_category_id = request.POST.get('category', '')
            category_id = None
            if encrypted_category_id:
                category_id = dec(str(encrypted_category_id))
                if not category_id:
                    messages.error(request, 'Invalid category selection. Please try again.')
                    return redirect('add_bouquet')
            
            occasion_ids_str = request.POST.get('occasions', '')
            occasion_ids = [id for id in occasion_ids_str.split(',') if id]
            is_active = request.POST.get('is_active', '1')

            errors = {}

            # ---------------- VALIDATION ---------------- #

            if not bouquet_name:
                errors['bouquet_name'] = 'Bouquet name is required.'

            if not short_description:
                errors['short_description'] = 'Short description is required.'

            if not description:
                errors['description'] = 'Full description is required.'
            
            # Validate category
            if not category_id:
                errors['category'] = 'Please select a product category.'

            try:
                price_decimal = Decimal(price)
                if price_decimal <= 0:
                    errors['price'] = 'Price must be greater than 0.'
            except (InvalidOperation, TypeError):
                errors['price'] = 'Invalid price format.'

            try:
                discount_int = int(discount) if discount else 0
                if discount_int < 0 or discount_int > 100:
                    errors['discount'] = 'Discount must be between 0 and 100.'
            except ValueError:
                errors['discount'] = 'Invalid discount value.'

            if not occasion_ids:
                errors['occasions'] = 'Select at least one occasion.'

            images = request.FILES.getlist('bouquet_images')

            if not images:
                errors['images'] = 'Upload at least one image.'
            elif len(images) > 5:
                errors['images'] = 'Maximum 5 images allowed.'

            if errors:
                for field, error in errors.items():
                    messages.error(request, error)
                
                # Re-fetch data for form re-render
                occasions = Occasion.objects.filter(is_active=1).order_by('name')
                vendors = Vendor.objects.filter(is_active=1).order_by('vendor_name')
                categories = parameter_master.objects.filter(
                    parameter_name='Product Categories',
                    isactive=1
                ).order_by('parameter_value')
                
                encrypted_categories = []
                for category in categories:
                    enc_id = enc(str(category.parameter_id))
                    if enc_id:
                        encrypted_categories.append({
                            'encrypted_id': enc_id,
                            'value': category.parameter_value,
                        })
                
                context = {
                    'occasions': occasions,
                    'vendors': vendors,
                    'categories': encrypted_categories,
                    'form_data': request.POST,
                    'selected_occasions': occasion_ids,
                    'errors': errors,
                }
                return render(request, 'masters/add_bouquet.html', context)

            # ---------------- SAVE DATA ---------------- #

            try:
                with transaction.atomic():

                    # Calculate discount price
                    discount_price = None
                    if discount_int > 0:
                        discount_price = price_decimal - (price_decimal * discount_int / 100)

                    # Generate unique slug
                    base_slug = slugify(bouquet_name)
                    slug = base_slug
                    counter = 1
                    while Bouquet.objects.filter(slug=slug).exists():
                        slug = f"{base_slug}-{counter}"
                        counter += 1

                    # Create bouquet with category
                    bouquet = Bouquet.objects.create(
                        name=bouquet_name,
                        slug=slug,
                        short_description=short_description,
                        description=description,
                        delivery_info=delivery_info,
                        instruction_text=instruction_text,
                        price=price_decimal,
                        discount_percent=discount_int,
                        discount_price=discount_price,
                        category_id=category_id,  # Add the category
                        is_active=1 if is_active == '1' else 0,
                        same_day_available=0,
                        is_featured=0
                    )

                    # ---------------- IMAGE SAVE ---------------- #

                    allowed_types = ['image/jpeg', 'image/png', 'image/webp', 'image/gif']

                    # Folder: bouquets/<bouquet_id>/
                    relative_path = f"bouquets/{bouquet.id}/"
                    upload_path = os.path.join(settings.MEDIA_ROOT, relative_path)
                    os.makedirs(upload_path, exist_ok=True)

                    for image_file in images:

                        if image_file.size > 6 * 1024 * 1024:
                            continue

                        if image_file.content_type not in allowed_types:
                            continue

                        ext = os.path.splitext(image_file.name)[1]
                        unique_filename = f"{uuid.uuid4().hex}{ext}"

                        full_path = os.path.join(upload_path, unique_filename)

                        with open(full_path, 'wb+') as destination:
                            for chunk in image_file.chunks():
                                destination.write(chunk)

                        db_image_path = f"{relative_path}{unique_filename}"

                        BouquetImage.objects.create(
                            bouquet=bouquet,
                            image_name=image_file.name,
                            image_path=db_image_path,
                            is_active=1,
                            created_by=request.user.id
                        )

                    # ---------------- OCCASIONS ---------------- #

                    occasions = Occasion.objects.filter(
                        id__in=occasion_ids,
                        is_active=1
                    )

                    for occasion in occasions:
                        BouquetOccasion.objects.create(
                            bouquet=bouquet,
                            occasion=occasion
                        )

                messages.success(request, "Bouquet created successfully!")
                return redirect('admin_dashboard')

            except Exception as e:
                logger.exception(str(e))
                messages.error(request, f"Something went wrong: {str(e)}")
                
                # Re-fetch data for form re-render
                occasions = Occasion.objects.filter(is_active=1).order_by('name')
                vendors = Vendor.objects.filter(is_active=1).order_by('vendor_name')
                categories = parameter_master.objects.filter(
                    parameter_name='Product Categories',
                    isactive=1
                ).order_by('parameter_value')
                
                encrypted_categories = []
                for category in categories:
                    enc_id = enc(str(category.parameter_id))
                    if enc_id:
                        encrypted_categories.append({
                            'encrypted_id': enc_id,
                            'value': category.parameter_value,
                        })
                
                context = {
                    'occasions': occasions,
                    'vendors': vendors,
                    'categories': encrypted_categories,
                    'form_data': request.POST,
                    'selected_occasions': occasion_ids,
                    'errors': errors,
                }
                return render(request, 'masters/add_bouquet.html', context)
        
    except Exception as e:
        logger.exception(f"Unexpected error in add_bouquet: {str(e)}")
        messages.error(request, 'Something went wrong. Please try again later.')
        return redirect('add_bouquet')

@no_direct_access
@login_required
@transaction.atomic
def bouquet_list(request):
    """
    Display list of all bouquets
    Only accessible to Admin (role_id=1)
    """
    try:
        if not request.user.is_authenticated:
            messages.error(request, 'Please login to access the dashboard.')
            return redirect('/')
        
        if request.user.role_id != 1:
            messages.error(request, 'You do not have permission to access this page.')
            return redirect('/')
        
        # Get all bouquets with related data including category
        bouquets = Bouquet.objects.all().order_by('-created_at').select_related('category').prefetch_related('occasions', 'images')
        
        # Get all active occasions for the filter dropdown
        occasions = Occasion.objects.filter(is_active=1).order_by('name')
        
        # Get all categories from parameter_master for the filter dropdown
        categories = parameter_master.objects.filter(
            parameter_name='Product Categories',
            isactive=1
        ).order_by('parameter_value')
        
        # Encrypt each category's ID before sending to template
        categories_list = []
        for cat in categories:
            cat.encrypted_id = enc(str(cat.parameter_id))
            categories_list.append(cat)

        occasions_list = []
        for occ in occasions:
            occ.encrypted_id = enc(str(occ.id))
            occasions_list.append(occ)
        
        # Add encrypted IDs and additional data
        bouquet_list = []
        for bouquet in bouquets:
            bouquet.encrypted_id = enc(str(bouquet.id))
            
            # Get primary image (first active image)
            primary_image = bouquet.images.filter(is_active=1).first()
            bouquet.primary_image = primary_image.image_path if primary_image else None
            
            # Get occasion names
            occasion_names = [occ.name for occ in bouquet.occasions.all()]
            bouquet.occasion_list = ', '.join(occasion_names[:3])  # Show first 3 occasions
            if len(occasion_names) > 3:
                bouquet.occasion_list += f' +{len(occasion_names)-3} more'
            
            # Add category name and ID for filtering
            bouquet.category_name = bouquet.category.parameter_value if bouquet.category else 'Uncategorized'
            # bouquet.category_id = bouquet.category.parameter_id if bouquet.category else None
            bouquet.category_id = (
                enc(str(bouquet.category.parameter_id)) if bouquet.category else None
            )
                
            bouquet_list.append(bouquet)
        
        context = {
            'bouquets': bouquet_list,
            'occasions': occasions_list,
            'categories': categories_list,  # Add categories to context
            "MEDIA_URL": settings.MEDIA_URL,
        }
        return render(request, 'masters/bouquet_list.html', context)
        
    except Exception as e:
        logger.exception(f"Error in bouquet_list: {str(e)}")
        messages.error(request, 'Something went wrong. Please try again later.')
        return redirect('admin_dashboard')

@no_direct_access
@login_required
def view_bouquet(request):
    """
    View bouquet details using encrypted ID from query parameter
    Only accessible to Admin (role_id=1)
    """
    try:
        if not request.user.is_authenticated:
            messages.error(request, 'Please login to access the dashboard.')
            return redirect('/')
        
        if request.user.role_id != 1:
            messages.error(request, 'You do not have permission to access this page.')
            return redirect('/')
        
        # Get encrypted ID from query parameter
        encrypted_id = request.GET.get('bouquet_id')
        
        if not encrypted_id:
            messages.error(request, 'Bouquet ID is required.')
            return redirect('bouquet_list')
        
        # Decrypt the bouquet ID
        decrypted_id = dec(str(encrypted_id))
        
        # Get bouquet with related data including category
        bouquet = get_object_or_404(
            Bouquet.objects.select_related('category').prefetch_related('occasions', 'images'), 
            id=decrypted_id
        )
        
        # Get all occasions for this bouquet
        occasions = bouquet.occasions.all()
        
        # Get all images for this bouquet
        images = bouquet.images.filter(is_active=1).order_by('id')
        
        context = {
            'bouquet': bouquet,
            'occasions': occasions,
            'images': images,
            'encrypted_id': encrypted_id,
            'category': bouquet.category,  # Add category to context
            "MEDIA_URL": settings.MEDIA_URL,
        }
        return render(request, 'masters/view_bouquet.html', context)
        
    except Exception as e:
        logger.exception(f"Error in view_bouquet: {str(e)}")
        messages.error(request, 'Something went wrong. Please try again later.')
        return redirect('bouquet_list')

@no_direct_access
@login_required
@transaction.atomic
def edit_bouquet(request):
    """
    Edit bouquet details using encrypted ID from query parameter
    Only accessible to Admin (role_id=1)
    """
    try:
        if not request.user.is_authenticated:
            messages.error(request, 'Please login to access the dashboard.')
            return redirect('/')
        
        if request.user.role_id != 1:
            messages.error(request, 'You do not have permission to access this page.')
            return redirect('/')
        
        # Get encrypted ID from query parameter
        encrypted_id = request.GET.get('bouquet_id')
        
        if not encrypted_id:
            messages.error(request, 'Bouquet ID is required.')
            return redirect('bouquet_list')
        
        # Decrypt the bouquet ID
        decrypted_id = dec(str(encrypted_id))
        
        # Get bouquet
        bouquet = get_object_or_404(
            Bouquet.objects.prefetch_related('occasions', 'images'), 
            id=decrypted_id
        )
        
        # Get all active occasions for selection
        occasions = Occasion.objects.filter(is_active=1).order_by('name')
        
        # Get all product categories from parameter_master
        categories = parameter_master.objects.filter(
            parameter_name='Product Categories',
            isactive=1
        ).order_by('parameter_value')
        
        # Encrypt category IDs for safe HTML output
        encrypted_categories = []
        for category in categories:
            enc_id = enc(str(category.parameter_id))
            if enc_id:
                encrypted_categories.append({
                    'encrypted_id': enc_id,
                    'value': category.parameter_value,
                    'original_id': category.parameter_id  # For debugging
                })
        
        # Get selected occasion IDs
        selected_occasion_ids = list(bouquet.occasions.values_list('id', flat=True))
        
        # Get all images
        images = bouquet.images.filter(is_active=1).order_by('id')
        
        # GET request - display form
        if request.method == 'GET':
            context = {
                'bouquet': bouquet,
                'occasions': occasions,
                'categories': encrypted_categories,
                'selected_occasions': [str(id) for id in selected_occasion_ids],  # Changed from selected_occasion_ids to selected_occasions
                'selected_category_id': enc(str(bouquet.category_id)) if bouquet.category_id else None,
                'images': images,
                'encrypted_id': encrypted_id,
                "MEDIA_URL": settings.MEDIA_URL,
            }
            return render(request, 'masters/edit_bouquet.html', context)
        
        # POST request - process form
        if request.method == 'POST':
            
            bouquet_name = request.POST.get('bouquet_name', '').strip()
            short_description = request.POST.get('short_description', '').strip()
            description = request.POST.get('description', '').strip()
            delivery_info = request.POST.get('delivery_info', '').strip()
            instruction_text = request.POST.get('instruction_text', '').strip()
            price = request.POST.get('price', 0)
            discount = request.POST.get('discount', 0)
            
            # Get and decrypt category ID
            encrypted_category_id = request.POST.get('category', '')
            category_id = None
            if encrypted_category_id:
                category_id = dec(str(encrypted_category_id))
            
            occasion_ids_str = request.POST.get('occasions', '')
            occasion_ids = [id for id in occasion_ids_str.split(',') if id]
            is_active = request.POST.get('is_active', '1')
            is_featured = request.POST.get('is_featured', '0')
            images_to_delete = request.POST.get('images_to_delete', '')
            
            errors = {}
            
            # ---------------- VALIDATION ---------------- #
            
            if not bouquet_name:
                errors['bouquet_name'] = 'Bouquet name is required.'
            
            if not short_description:
                errors['short_description'] = 'Short description is required.'
            
            if not description:
                errors['description'] = 'Full description is required.'
            
            if not category_id:
                errors['category'] = 'Please select a product category.'
            
            try:
                price_decimal = Decimal(price)
                if price_decimal <= 0:
                    errors['price'] = 'Price must be greater than 0.'
            except (InvalidOperation, TypeError):
                errors['price'] = 'Invalid price format.'
            
            try:
                discount_int = int(discount) if discount else 0
                if discount_int < 0 or discount_int > 100:
                    errors['discount'] = 'Discount must be between 0 and 100.'
            except ValueError:
                errors['discount'] = 'Invalid discount value.'
            
            if not occasion_ids:
                errors['occasions'] = 'Select at least one occasion.'
            
            if errors:
                for error in errors.values():
                    messages.error(request, error)
                return redirect(f'{request.path}?bouquet_id={encrypted_id}')
            
            # ---------------- UPDATE DATA ---------------- #
            
            try:
                with transaction.atomic():
                    
                    # Calculate discount price
                    discount_price = None
                    if discount_int > 0:
                        discount_price = price_decimal - (price_decimal * discount_int / 100)
                    
                    # Update slug if name changed
                    if bouquet.name != bouquet_name:
                        base_slug = slugify(bouquet_name)
                        slug = base_slug
                        counter = 1
                        while Bouquet.objects.filter(slug=slug).exclude(id=decrypted_id).exists():
                            slug = f"{base_slug}-{counter}"
                            counter += 1
                        bouquet.slug = slug
                    
                    # Update bouquet
                    bouquet.name = bouquet_name
                    bouquet.short_description = short_description
                    bouquet.description = description
                    bouquet.delivery_info = delivery_info
                    bouquet.instruction_text = instruction_text
                    bouquet.price = price_decimal
                    bouquet.discount_percent = discount_int
                    bouquet.discount_price = discount_price
                    bouquet.category_id = category_id  # Update category
                    bouquet.is_active = 1 if is_active == '1' else 0
                    bouquet.is_featured = 1 if is_featured == '1' else 0
                    
                    bouquet.save()
                    
                    # ---------------- DELETE MARKED IMAGES ---------------- #
                    if images_to_delete:
                        delete_ids = [int(id) for id in images_to_delete.split(',') if id]
                        BouquetImage.objects.filter(
                            id__in=delete_ids,
                            bouquet=bouquet
                        ).delete()
                    
                    # ---------------- UPDATE OCCASIONS ---------------- #
                    
                    # Clear existing occasions
                    BouquetOccasion.objects.filter(bouquet=bouquet).delete()
                    
                    # Add new occasions
                    new_occasions = Occasion.objects.filter(
                        id__in=occasion_ids,
                        is_active=1
                    )
                    
                    for occasion in new_occasions:
                        BouquetOccasion.objects.create(
                            bouquet=bouquet,
                            occasion=occasion
                        )
                    
                    # ---------------- HANDLE NEW IMAGES ---------------- #
                    
                    new_images = request.FILES.getlist('bouquet_images')
                    
                    if new_images:
                        allowed_types = ['image/jpeg', 'image/png', 'image/webp', 'image/gif']
                        
                        # Check total images count
                        current_count = bouquet.images.filter(is_active=1).count()
                        if current_count + len(new_images) > 5:
                            messages.warning(request, f'Maximum 5 images allowed. Some images were not uploaded.')
                        
                        # Folder: bouquets/<bouquet_id>/
                        relative_path = f"bouquets/{bouquet.id}/"
                        upload_path = os.path.join(settings.MEDIA_ROOT, relative_path)
                        os.makedirs(upload_path, exist_ok=True)
                        
                        for image_file in new_images[:5 - current_count]:  # Limit to 5 total
                            
                            if image_file.size > 6 * 1024 * 1024:
                                continue
                            
                            if image_file.content_type not in allowed_types:
                                continue
                            
                            ext = os.path.splitext(image_file.name)[1]
                            unique_filename = f"{uuid.uuid4().hex}{ext}"
                            
                            full_path = os.path.join(upload_path, unique_filename)
                            
                            with open(full_path, 'wb+') as destination:
                                for chunk in image_file.chunks():
                                    destination.write(chunk)
                            
                            db_image_path = f"{relative_path}{unique_filename}"
                            
                            BouquetImage.objects.create(
                                bouquet=bouquet,
                                image_name=image_file.name,
                                image_path=db_image_path,
                                is_active=1,
                                created_by=request.user.id
                            )
                    
                messages.success(request, "Bouquet updated successfully!")
                return redirect('bouquet_list')
                
            except Exception as e:
                logger.exception(str(e))
                messages.error(request, "Something went wrong while updating.")
                return redirect(f'{request.path}?bouquet_id={encrypted_id}')
             
    except Exception as e:
        logger.exception(f"Unexpected error in edit_bouquet: {str(e)}")
        messages.error(request, 'Something went wrong. Please try again later.')
        return redirect('bouquet_list')

@no_direct_access
@login_required
@transaction.atomic
def delete_bouquet(request):
    """
    Delete bouquet
    Only accessible to Admin (role_id=1)
    """
    try:
        if not request.user.is_authenticated:
            messages.error(request, 'Please login to access the dashboard.')
            return redirect('/')
        
        if request.user.role_id != 1:
            messages.error(request, 'You do not have permission to perform this action.')
            return redirect('/')
        
        if request.method == 'POST':
            encrypted_bouquet_id = request.POST.get('bouquet_id')
            
            if not encrypted_bouquet_id:
                messages.error(request, 'Bouquet ID is required.')
                return redirect('bouquet_list')
            
            try:
                # Decrypt the bouquet ID
                bouquet_id = dec(str(encrypted_bouquet_id))
                bouquet = Bouquet.objects.get(id=bouquet_id)
                
                bouquet_name = bouquet.name
                
                # Delete images from filesystem
                images = BouquetImage.objects.filter(bouquet=bouquet)
                for image in images:
                    if image.image_path:
                        image_path = os.path.join(settings.MEDIA_ROOT, image.image_path)
                        if os.path.exists(image_path):
                            os.remove(image_path)
                
                # Delete bouquet (cascades to BouquetImage and BouquetOccasion)
                bouquet.delete()
                
                messages.success(request, f"Bouquet '{bouquet_name}' deleted successfully!")
                
            except Bouquet.DoesNotExist:
                messages.error(request, 'Bouquet not found.')
            except Exception as e:
                logger.exception(f"Error deleting bouquet: {str(e)}")
                messages.error(request, 'Something went wrong while deleting the bouquet.')
        
        return redirect('bouquet_list')
        
    except Exception as e:
        logger.exception(f"Unexpected error in delete_bouquet: {str(e)}")
        messages.error(request, 'Something went wrong. Please try again later.')
        return redirect('bouquet_list')
    
# vendor list

@no_direct_access
@login_required
@transaction.atomic
def vendor_list(request):
    """
    Display list of all vendors
    Only accessible to Admin (role_id=1)
    """
    try:
        if not request.user.is_authenticated:
            messages.error(request, 'Please login to access the dashboard.')
            return redirect('/')
        
        if request.user.role_id != 1:
            messages.error(request, 'You do not have permission to access this page.')
            return redirect('/')
        
        # Get all vendors
        vendors = Vendor.objects.all().order_by('-created_at')
        vendor_list = []
        for ven in vendors:
            ven.encrypted_id = enc(str(ven.id))  # Add encrypted ID as attribute
            vendor_list.append(ven)
        
        context = {
            'vendors': vendor_list,
        }
        return render(request, 'masters/vendor_list.html', context)
        
    except Exception as e:
        logger.exception(f"Error in vendor_list: {str(e)}")
        messages.error(request, 'Something went wrong. Please try again later.')
        return redirect('admin_dashboard')

@no_direct_access
@login_required
@transaction.atomic
def add_vendor(request):
    """
    Add new vendor
    Only accessible to Admin (role_id=1)
    """
    try:
        if not request.user.is_authenticated:
            messages.error(request, 'Please login to access the dashboard.')
            return redirect('/')
        
        if request.user.role_id != 1:
            messages.error(request, 'You do not have permission to access this page.')
            return redirect('/')
        
        # Get all delivery pincodes for dropdown - CHANGE HERE
        delivery_pincodes = DeliveryPincode.objects.filter(is_active=1).order_by('pincode')
        pincode_dict = {p.pincode: p.place_name for p in delivery_pincodes}
        
        # GET request - display form
        if request.method == 'GET':
            context = {
                'delivery_pincodes': pincode_dict,  # Now passing as dict, not JSON
                'form_data': request.session.pop('form_data', {}),
            }
            return render(request, 'masters/add_vendor.html', context)
        
        # POST request - process form
        if request.method == 'POST':
            
            vendor_name = request.POST.get('vendor_name', '').strip()
            phone_no = request.POST.get('phone_no', '').strip()
            email = request.POST.get('email', '').strip()
            pincode = request.POST.get('pincode', '').strip()
            vendor_address = request.POST.get('vendor_address', '').strip()
            is_active = request.POST.get('is_active', '0')
            
            errors = {}
            
            # ---------------- VALIDATION ---------------- #
            
            if not vendor_name:
                errors['vendor_name'] = 'Vendor name is required.'
            elif len(vendor_name) < 3:
                errors['vendor_name'] = 'Vendor name must be at least 3 characters.'
            
            if not phone_no:
                errors['phone_no'] = 'Phone number is required.'
            elif not phone_no.isdigit() or len(phone_no) != 10:
                errors['phone_no'] = 'Please enter a valid 10-digit mobile number.'
            
            if email and '@' not in email:
                errors['email'] = 'Please enter a valid email address.'
            
            if not pincode:
                errors['pincode'] = 'Pincode is required.'
            else:
                # Check if pincode exists in delivery_pincodes
                if pincode not in pincode_dict:
                    errors['pincode'] = 'Invalid pincode selected.'
            
            if errors:
                # Store form data in session
                request.session['form_data'] = request.POST.dict()
                for error in errors.values():
                    messages.error(request, error)
                return redirect('add_vendor')
            
            # ---------------- SAVE DATA ---------------- #
            
            try:
                with transaction.atomic():
                    
                    # Get area_name from pincode_dict - CHANGE HERE
                    area_name = pincode_dict.get(pincode, '')
                    
                    # Create vendor
                    vendor = Vendor.objects.create(
                        vendor_name=vendor_name,
                        phone_no=phone_no,
                        email=email if email else None,
                        area_name=area_name,  # Now using place name from delivery_pincodes
                        pincode=pincode,
                        vendor_address=vendor_address,
                        is_active=1 if is_active == '1' else 0,
                        created_by=request.user.email or 'admin'
                    )
                    
                messages.success(request, f"Vendor '{vendor_name}' created successfully!")
                return redirect('vendor_list')
                
            except Exception as e:
                logger.exception(f"Error creating vendor: {str(e)}")
                messages.error(request, "Something went wrong while saving the vendor.")
                return redirect('add_vendor')
                
    except Exception as e:
        logger.exception(f"Unexpected error in add_vendor: {str(e)}")
        messages.error(request, 'Something went wrong. Please try again later.')
        return redirect('add_vendor')

@no_direct_access
@login_required
def view_vendor(request):
    """
    View vendor details using encrypted ID from query parameter
    Only accessible to Admin (role_id=1)
    """
    try:
        if not request.user.is_authenticated:
            messages.error(request, 'Please login to access the dashboard.')
            return redirect('/')
        
        if request.user.role_id != 1:
            messages.error(request, 'You do not have permission to access this page.')
            return redirect('/')
        
        # Get encrypted ID from query parameter
        encrypted_id = request.GET.get('vendor_id')
        
        if not encrypted_id:
            messages.error(request, 'Vendor ID is required.')
            return redirect('vendor_list')
        
        # Decrypt the vendor ID
        decrypted_id = dec(str(encrypted_id))
        
        # Get vendor
        vendor = get_object_or_404(Vendor, id=decrypted_id)
        
        context = {
            'vendor': vendor,
            'encrypted_id': encrypted_id,
        }
        return render(request, 'masters/view_vendor.html', context)
        
    except Exception as e:
        logger.exception(f"Error in view_vendor: {str(e)}")
        messages.error(request, 'Something went wrong. Please try again later.')
        return redirect('vendor_list')

@no_direct_access
@login_required
@transaction.atomic
def edit_vendor(request):
    """
    Edit vendor details using encrypted ID from query parameter
    Only accessible to Admin (role_id=1)
    """
    try:
        if not request.user.is_authenticated:
            messages.error(request, 'Please login to access the dashboard.')
            return redirect('/')
        
        if request.user.role_id != 1:
            messages.error(request, 'You do not have permission to access this page.')
            return redirect('/')
        
        # Get encrypted ID from query parameter
        encrypted_id = request.GET.get('vendor_id')
        
        if not encrypted_id:
            messages.error(request, 'Vendor ID is required.')
            return redirect('vendor_list')
        
        # Decrypt the vendor ID
        decrypted_id = dec(str(encrypted_id))
        
        # Get vendor
        vendor = get_object_or_404(Vendor, id=decrypted_id)
        
        # Get all delivery pincodes for dropdown
        delivery_pincodes = DeliveryPincode.objects.filter(is_active=1).order_by('pincode')
        pincode_dict = {p.pincode: p.place_name for p in delivery_pincodes}
        
        # GET request - display form
        if request.method == 'GET':
            context = {
                'vendor': vendor,
                'delivery_pincodes': pincode_dict,
                'encrypted_id': encrypted_id,  # Pass back to template for form action
            }
            return render(request, 'masters/edit_vendor.html', context)
        
        # POST request - process form
        if request.method == 'POST':
            
            vendor_name = request.POST.get('vendor_name', '').strip()
            phone_no = request.POST.get('phone_no', '').strip()
            email = request.POST.get('email', '').strip()
            pincode = request.POST.get('pincode', '').strip()
            vendor_address = request.POST.get('vendor_address', '').strip()
            is_active = request.POST.get('is_active', '0')
            
            errors = {}
            
            # ---------------- VALIDATION ---------------- #
            
            if not vendor_name:
                errors['vendor_name'] = 'Vendor name is required.'
            elif len(vendor_name) < 3:
                errors['vendor_name'] = 'Vendor name must be at least 3 characters.'
            
            if not phone_no:
                errors['phone_no'] = 'Phone number is required.'
            elif not phone_no.isdigit() or len(phone_no) != 10:
                errors['phone_no'] = 'Please enter a valid 10-digit mobile number.'
            
            if email and '@' not in email:
                errors['email'] = 'Please enter a valid email address.'
            
            if not pincode:
                errors['pincode'] = 'Pincode is required.'
            else:
                # Check if pincode exists in delivery_pincodes
                if pincode not in pincode_dict:
                    errors['pincode'] = 'This pincode is not in our delivery network.'
            
            if errors:
                for error in errors.values():
                    messages.error(request, error)
                return redirect(f'{request.path}?vendor_id={encrypted_id}')
            
            # ---------------- UPDATE DATA ---------------- #
            
            try:
                with transaction.atomic():
                    
                    # Get area_name from pincode_dict
                    area_name = pincode_dict.get(pincode, '')
                    
                    # Update vendor
                    vendor.vendor_name = vendor_name
                    vendor.phone_no = phone_no
                    vendor.email = email if email else None
                    vendor.area_name = area_name
                    vendor.pincode = pincode
                    vendor.vendor_address = vendor_address
                    vendor.is_active = 1 if is_active == '1' else 0
                    
                    vendor.save()
                    
                messages.success(request, f"Vendor '{vendor_name}' updated successfully!")
                return redirect('vendor_list')
                
            except Exception as e:
                logger.exception(f"Error updating vendor: {str(e)}")
                messages.error(request, "Something went wrong while updating the vendor.")
                return redirect(f'{request.path}?vendor_id={encrypted_id}')
                
    except Exception as e:
        logger.exception(f"Unexpected error in edit_vendor: {str(e)}")
        messages.error(request, 'Something went wrong. Please try again later.')
        return redirect('vendor_list')

@no_direct_access
@login_required
@transaction.atomic
def delete_vendor(request):
    """
    Delete vendor
    Only accessible to Admin (role_id=1)
    """
    try:
        if not request.user.is_authenticated:
            messages.error(request, 'Please login to access the dashboard.')
            return redirect('/')
        
        if request.user.role_id != 1:
            messages.error(request, 'You do not have permission to perform this action.')
            return redirect('/')
        
        if request.method == 'POST':
            encrypted_vendor_id = request.POST.get('vendor_id')
            
            try:
                # Decrypt the vendor ID
                vendor_id = dec(str(encrypted_vendor_id))
                vendor = Vendor.objects.get(id=vendor_id)
                
                vendor_name = vendor.vendor_name
                vendor.delete()
                
                messages.success(request, f"Vendor '{vendor_name}' deleted successfully!")
                
            except Vendor.DoesNotExist:
                messages.error(request, 'Vendor not found.')
            except Exception as e:
                logger.exception(f"Error deleting vendor: {str(e)}")
                messages.error(request, 'Something went wrong while deleting the vendor.')
        
        return redirect('vendor_list')
        
    except Exception as e:
        logger.exception(f"Unexpected error in delete_vendor: {str(e)}")
        messages.error(request, 'Something went wrong. Please try again later.')
        return redirect('vendor_list')
    
# occasion list

@no_direct_access
@login_required
@transaction.atomic
def occasion_list(request):
    """
    Display list of all occasions
    Only accessible to Admin (role_id=1)
    """
    try:
        if not request.user.is_authenticated:
            messages.error(request, 'Please login to access the dashboard.')
            return redirect('/')
        
        if request.user.role_id != 1:
            messages.error(request, 'You do not have permission to access this page.')
            return redirect('/')
        
        # Get all occasions
        occasions = Occasion.objects.all().order_by('-created_at')
        occasion_list = []
        for occ in occasions:
            occ.encrypted_id = enc(str(occ.id))
            occasion_list.append(occ)
        
        context = {
            'occasions': occasion_list,
        }
        return render(request, 'masters/occasion_list.html', context)
        
    except Exception as e:
        logger.exception(f"Error in occasion_list: {str(e)}")
        messages.error(request, 'Something went wrong. Please try again later.')
        return redirect('admin_dashboard')

@no_direct_access
@login_required
@transaction.atomic
def add_occasion(request):
    """
    Add new occasion
    Only accessible to Admin (role_id=1)
    """
    try:
        if not request.user.is_authenticated:
            messages.error(request, 'Please login to access the dashboard.')
            return redirect('/')
        
        if request.user.role_id != 1:
            messages.error(request, 'You do not have permission to access this page.')
            return redirect('/')
        
        # GET request - display form
        if request.method == 'GET':
            context = {
                'form_data': request.session.pop('form_data', {}),
            }
            return render(request, 'masters/add_occasion.html', context)
        
        # POST request - process form
        if request.method == 'POST':
            
            name = request.POST.get('name', '').strip()
            icon = request.POST.get('icon', '').strip()
            is_active = request.POST.get('is_active', '0')
            
            errors = {}
            
            # ---------------- VALIDATION ---------------- #
            
            if not name:
                errors['name'] = 'Occasion name is required.'
            elif len(name) < 3:
                errors['name'] = 'Occasion name must be at least 3 characters.'
            else:
                # Check if occasion with same name already exists
                if Occasion.objects.filter(name__iexact=name).exists():
                    errors['name'] = 'An occasion with this name already exists.'
            
            if errors:
                # Store form data in session
                request.session['form_data'] = request.POST.dict()
                for error in errors.values():
                    messages.error(request, error)
                return redirect('add_occasion')
            
            # ---------------- SAVE DATA ---------------- #
            
            try:
                with transaction.atomic():
                    
                    # Generate slug from name
                    from django.utils.text import slugify
                    base_slug = slugify(name)
                    slug = base_slug
                    counter = 1
                    while Occasion.objects.filter(slug=slug).exists():
                        slug = f"{base_slug}-{counter}"
                        counter += 1
                    
                    # Create occasion
                    occasion = Occasion.objects.create(
                        name=name,
                        slug=slug,
                        icon=icon if icon else None,
                        is_active=1 if is_active == '1' else 0
                    )
                    
                messages.success(request, f"Occasion '{name}' created successfully!")
                return redirect('occasion_list')
                
            except Exception as e:
                logger.exception(f"Error creating occasion: {str(e)}")
                messages.error(request, "Something went wrong while saving the occasion.")
                return redirect('add_occasion')
                
    except Exception as e:
        logger.exception(f"Unexpected error in add_occasion: {str(e)}")
        messages.error(request, 'Something went wrong. Please try again later.')
        return redirect('add_occasion')

@no_direct_access
@login_required
def view_occasion(request):
    """
    View occasion details using encrypted ID from query parameter
    Only accessible to Admin (role_id=1)
    """
    try:
        if not request.user.is_authenticated:
            messages.error(request, 'Please login to access the dashboard.')
            return redirect('/')
        
        if request.user.role_id != 1:
            messages.error(request, 'You do not have permission to access this page.')
            return redirect('/')
        
        # Get encrypted ID from query parameter
        encrypted_id = request.GET.get('occasion_id')
        
        if not encrypted_id:
            messages.error(request, 'Occasion ID is required.')
            return redirect('occasion_list')
        
        # Decrypt the occasion ID
        decrypted_id = dec(str(encrypted_id))
        
        # Get occasion
        occasion = get_object_or_404(Occasion, id=decrypted_id)
        
        context = {
            'occasion': occasion,
            'encrypted_id': encrypted_id,
        }
        return render(request, 'masters/view_occasion.html', context)
        
    except Exception as e:
        logger.exception(f"Error in view_occasion: {str(e)}")
        messages.error(request, 'Something went wrong. Please try again later.')
        return redirect('occasion_list')

@no_direct_access
@login_required
@transaction.atomic
def edit_occasion(request):
    """
    Edit occasion details using encrypted ID from query parameter
    Only accessible to Admin (role_id=1)
    """
    try:
        if not request.user.is_authenticated:
            messages.error(request, 'Please login to access the dashboard.')
            return redirect('/')
        
        if request.user.role_id != 1:
            messages.error(request, 'You do not have permission to access this page.')
            return redirect('/')
        
        # Get encrypted ID from query parameter
        encrypted_id = request.GET.get('occasion_id')
        
        if not encrypted_id:
            messages.error(request, 'Occasion ID is required.')
            return redirect('occasion_list')
        
        # Decrypt the occasion ID
        decrypted_id = dec(str(encrypted_id))
        
        # Get occasion
        occasion = get_object_or_404(Occasion, id=decrypted_id)
        
        # GET request - display form
        if request.method == 'GET':
            context = {
                'occasion': occasion,
                'encrypted_id': encrypted_id,
            }
            return render(request, 'masters/edit_occasion.html', context)
        
        # POST request - process form
        if request.method == 'POST':
            
            name = request.POST.get('name', '').strip()
            icon = request.POST.get('icon', '').strip()
            is_active = request.POST.get('is_active', '0')
            
            errors = {}
            
            # ---------------- VALIDATION ---------------- #
            
            if not name:
                errors['name'] = 'Occasion name is required.'
            elif len(name) < 3:
                errors['name'] = 'Occasion name must be at least 3 characters.'
            else:
                # Check if another occasion with same name exists (excluding current)
                if Occasion.objects.filter(name__iexact=name).exclude(id=decrypted_id).exists():
                    errors['name'] = 'An occasion with this name already exists.'
            
            if errors:
                for error in errors.values():
                    messages.error(request, error)
                return redirect(f'{request.path}?occasion_id={encrypted_id}')
            
            # ---------------- UPDATE DATA ---------------- #
            
            try:
                with transaction.atomic():
                    
                    # Update slug if name changed
                    from django.utils.text import slugify
                    if occasion.name != name:
                        base_slug = slugify(name)
                        slug = base_slug
                        counter = 1
                        while Occasion.objects.filter(slug=slug).exclude(id=decrypted_id).exists():
                            slug = f"{base_slug}-{counter}"
                            counter += 1
                        occasion.slug = slug
                    
                    # Update occasion
                    occasion.name = name
                    occasion.icon = icon if icon else None
                    occasion.is_active = 1 if is_active == '1' else 0
                    
                    occasion.save()
                    
                messages.success(request, f"Occasion '{name}' updated successfully!")
                return redirect('occasion_list')
                
            except Exception as e:
                logger.exception(f"Error updating occasion: {str(e)}")
                messages.error(request, "Something went wrong while updating the occasion.")
                return redirect(f'{request.path}?occasion_id={encrypted_id}')
                
    except Exception as e:
        logger.exception(f"Unexpected error in edit_occasion: {str(e)}")
        messages.error(request, 'Something went wrong. Please try again later.')
        return redirect('occasion_list')

@no_direct_access
@login_required
@transaction.atomic
def delete_occasion(request):
    """
    Delete occasion
    Only accessible to Admin (role_id=1)
    """
    try:
        if not request.user.is_authenticated:
            messages.error(request, 'Please login to access the dashboard.')
            return redirect('/')
        
        if request.user.role_id != 1:
            messages.error(request, 'You do not have permission to perform this action.')
            return redirect('/')
        
        if request.method == 'POST':
            encrypted_occasion_id = request.POST.get('occasion_id')
            
            if not encrypted_occasion_id:
                messages.error(request, 'Occasion ID is required.')
                return redirect('occasion_list')
            
            try:
                # Decrypt the occasion ID
                occasion_id = dec(str(encrypted_occasion_id))
                occasion = Occasion.objects.get(id=occasion_id)
                
                occasion_name = occasion.name
                occasion.delete()
                
                messages.success(request, f"Occasion '{occasion_name}' deleted successfully!")
                
            except Occasion.DoesNotExist:
                messages.error(request, 'Occasion not found.')
            except Exception as e:
                logger.exception(f"Error deleting occasion: {str(e)}")
                messages.error(request, 'Something went wrong while deleting the occasion.')
        
        return redirect('occasion_list')
        
    except Exception as e:
        logger.exception(f"Unexpected error in delete_occasion: {str(e)}")
        messages.error(request, 'Something went wrong. Please try again later.')
        return redirect('occasion_list')

# user management
    
@no_direct_access
@login_required
@transaction.atomic
def user_list(request):
    """
    Display list of all users with filtering
    Only accessible to Admin (role_id=1)
    """
    try:
        if not request.user.is_authenticated:
            messages.error(request, 'Please login to access the dashboard.')
            return redirect('/')
        
        if request.user.role_id != 1:
            messages.error(request, 'You do not have permission to access this page.')
            return redirect('/')
        
        # Get filter parameters from request
        search_query = request.GET.get('search', '')
        role_filter = request.GET.get('role', '')
        status_filter = request.GET.get('status', '')
        
        # Base queryset
        users = CustomUser.objects.all().order_by('-date_joined')
        
        # Apply filters
        if search_query:
            users = users.filter(
                models.Q(full_name__icontains=search_query) |
                models.Q(email__icontains=search_query) |
                models.Q(phone__icontains=search_query) |
                models.Q(first_name__icontains=search_query) |
                models.Q(last_name__icontains=search_query)
            )
        
        if role_filter:
            users = users.filter(role_id=role_filter)
        
        if status_filter == 'active':
            users = users.filter(is_active=True)
        elif status_filter == 'inactive':
            users = users.filter(is_active=False)
        
        # Add encrypted IDs
        user_list = []
        for user in users:
            user.encrypted_id = enc(str(user.id))
            user_list.append(user)
        
        # Get roles for filter dropdown
        roles = Roles.objects.all().order_by('role_name')
        
        context = {
            'users': user_list,
            'roles': roles,
            'search_query': search_query,
            'role_filter': role_filter,
            'status_filter': status_filter,
        }
        return render(request, 'masters/user_list.html', context)
        
    except Exception as e:
        logger.exception(f"Error in user_list: {str(e)}")
        messages.error(request, 'Something went wrong. Please try again later.')
        return redirect('admin_dashboard')

@no_direct_access
@login_required
@transaction.atomic
def add_user(request):
    """
    Add new user
    Only accessible to Admin (role_id=1)
    """
    try:
        if not request.user.is_authenticated:
            messages.error(request, 'Please login to access the dashboard.')
            return redirect('/')
        
        if request.user.role_id != 1:
            messages.error(request, 'You do not have permission to access this page.')
            return redirect('/')
        
        # Get all roles for dropdown
        roles = Roles.objects.all().order_by('role_name')
        
        # GET request - display form
        if request.method == 'GET':
            context = {
                'roles': roles,
                'form_data': request.session.pop('form_data', {}),
            }
            return render(request, 'masters/add_user.html', context)
        
        # POST request - process form
        if request.method == 'POST':
            
            first_name = request.POST.get('first_name', '').strip()
            last_name = request.POST.get('last_name', '').strip()
            email = request.POST.get('email', '').strip().lower()
            phone = request.POST.get('phone', '').strip()
            role_id = request.POST.get('role_id', '').strip()
            password = request.POST.get('password', '')
            confirm_password = request.POST.get('confirm_password', '')
            is_active = request.POST.get('is_active', '0')
            user_type = request.POST.get('user_type', 'guest')
            
            errors = {}
            
            # ---------------- VALIDATION ---------------- #
            
            # Name validation
            if not first_name:
                errors['first_name'] = 'First name is required.'
            
            # Email validation
            if not email:
                errors['email'] = 'Email address is required.'
            else:
                # Check if email already exists
                if CustomUser.objects.filter(email=email).exists():
                    errors['email'] = 'A user with this email already exists.'
            
            # Phone validation (optional but if provided, must be valid)
            if phone and (not phone.isdigit() or len(phone) not in [10, 12]):
                errors['phone'] = 'Please enter a valid phone number (10 digits).'
            
            # Role validation
            if not role_id:
                errors['role_id'] = 'Please select a role.'
            else:
                try:
                    role = Roles.objects.get(id=role_id)
                except Roles.DoesNotExist:
                    errors['role_id'] = 'Invalid role selected.'
            
            # Password validation
            if not password:
                errors['password'] = 'Password is required.'
            elif len(password) < 8:
                errors['password'] = 'Password must be at least 8 characters long.'
            elif not any(char.isdigit() for char in password):
                errors['password'] = 'Password must contain at least one number.'
            elif not any(char.isupper() for char in password):
                errors['password'] = 'Password must contain at least one uppercase letter.'
            elif not any(char.islower() for char in password):
                errors['password'] = 'Password must contain at least one lowercase letter.'
            elif not any(char in '!@#$%^&*()_+-=[]{}|;:,.<>?' for char in password):
                errors['password'] = 'Password must contain at least one special character.'
            
            # Confirm password
            if password != confirm_password:
                errors['confirm_password'] = 'Passwords do not match.'
            
            if errors:
                # Store form data in session
                request.session['form_data'] = request.POST.dict()
                for error in errors.values():
                    messages.error(request, error)
                return redirect('add_user')
            
            # ---------------- SAVE DATA ---------------- #
            
            try:
                with transaction.atomic():
                    
                    # Generate full name
                    full_name = f"{first_name} {last_name}".strip() if last_name else first_name
                    
                    # Create user
                    user = CustomUser.objects.create_user(
                        email=email,
                        password=password,
                        first_name=first_name,
                        last_name=last_name,
                        full_name=full_name,
                        phone=phone if phone else None,
                        role_id=int(role_id),
                        user_type=user_type,
                        is_active=1 if is_active == '1' else 0,
                        is_staff=1 if user_type == 'admin' else 0,
                        first_time_login=1
                    )
                    
                    # Store password in PasswordStorage (if needed)
                    PasswordStorage.objects.create(
                        user=user,
                        password_text=password  # Note: This stores plain text - consider encrypting
                    )
                    
                messages.success(request, f"User '{email}' created successfully!")
                return redirect('user_list')
                
            except Exception as e:
                logger.exception(f"Error creating user: {str(e)}")
                messages.error(request, "Something went wrong while saving the user.")
                return redirect('add_user')
                
    except Exception as e:
        logger.exception(f"Unexpected error in add_user: {str(e)}")
        messages.error(request, 'Something went wrong. Please try again later.')
        return redirect('add_user')

@no_direct_access
@login_required
def view_user(request):
    """
    View user details using encrypted ID from query parameter
    Only accessible to Admin (role_id=1)
    """
    try:
        if not request.user.is_authenticated:
            messages.error(request, 'Please login to access the dashboard.')
            return redirect('/')
        
        if request.user.role_id != 1:
            messages.error(request, 'You do not have permission to access this page.')
            return redirect('/')
        
        # Get encrypted ID from query parameter
        encrypted_id = request.GET.get('user_id')
        
        if not encrypted_id:
            messages.error(request, 'User ID is required.')
            return redirect('user_list')
        
        # Decrypt the user ID
        decrypted_id = dec(str(encrypted_id))
        
        # Get user
        user = get_object_or_404(CustomUser, id=decrypted_id)
        
        # Get user role
        role = None
        if user.role_id:
            try:
                role = Roles.objects.get(id=user.role_id)
            except Roles.DoesNotExist:
                pass
        
        # Get password storage (if needed)
        password_storage = PasswordStorage.objects.filter(user=user).first()
        
        context = {
            'user': user,
            'role': role,
            'password_storage': password_storage,
            'encrypted_id': encrypted_id,
        }
        return render(request, 'masters/view_user.html', context)
        
    except Exception as e:
        logger.exception(f"Error in view_user: {str(e)}")
        messages.error(request, 'Something went wrong. Please try again later.')
        return redirect('user_list')

@no_direct_access
@login_required
@transaction.atomic
def edit_user(request):
    """
    Edit user details using encrypted ID from query parameter
    Only accessible to Admin (role_id=1)
    """
    try:
        if not request.user.is_authenticated:
            messages.error(request, 'Please login to access the dashboard.')
            return redirect('/')
        
        if request.user.role_id != 1:
            messages.error(request, 'You do not have permission to access this page.')
            return redirect('/')
        
        # Get encrypted ID from query parameter
        encrypted_id = request.GET.get('user_id')
        
        if not encrypted_id:
            messages.error(request, 'User ID is required.')
            return redirect('user_list')
        
        # Decrypt the user ID
        decrypted_id = dec(str(encrypted_id))
        
        # Get user
        user = get_object_or_404(CustomUser, id=decrypted_id)
        
        # Get all roles for dropdown
        roles = Roles.objects.all().order_by('role_name')
        
        # GET request - display form
        if request.method == 'GET':
            context = {
                'user': user,
                'roles': roles,
                'encrypted_id': encrypted_id,
            }
            return render(request, 'masters/edit_user.html', context)
        
        # POST request - process form
        if request.method == 'POST':
            
            first_name = request.POST.get('first_name', '').strip()
            last_name = request.POST.get('last_name', '').strip()
            phone = request.POST.get('phone', '').strip()
            role_id = request.POST.get('role_id', '').strip()
            is_active = request.POST.get('is_active', '0')
            user_type = request.POST.get('user_type', 'guest')
            change_password = request.POST.get('change_password', '0')
            new_password = request.POST.get('new_password', '')
            confirm_new_password = request.POST.get('confirm_new_password', '')
            
            errors = {}
            
            # ---------------- VALIDATION ---------------- #
            
            # Name validation
            if not first_name:
                errors['first_name'] = 'First name is required.'
            
            # Phone validation (optional but if provided, must be valid)
            if phone and (not phone.isdigit() or len(phone) not in [10, 12]):
                errors['phone'] = 'Please enter a valid phone number (10 digits).'
            
            # Role validation
            if not role_id:
                errors['role_id'] = 'Please select a role.'
            else:
                try:
                    role = Roles.objects.get(id=role_id)
                except Roles.DoesNotExist:
                    errors['role_id'] = 'Invalid role selected.'
            
            # Password validation (if changing password)
            if change_password == '1':
                if not new_password:
                    errors['new_password'] = 'New password is required.'
                elif len(new_password) < 8:
                    errors['new_password'] = 'Password must be at least 8 characters long.'
                elif not any(char.isdigit() for char in new_password):
                    errors['new_password'] = 'Password must contain at least one number.'
                elif not any(char.isupper() for char in new_password):
                    errors['new_password'] = 'Password must contain at least one uppercase letter.'
                elif not any(char.islower() for char in new_password):
                    errors['new_password'] = 'Password must contain at least one lowercase letter.'
                elif not any(char in '!@#$%^&*()_+-=[]{}|;:,.<>?' for char in new_password):
                    errors['new_password'] = 'Password must contain at least one special character.'
                
                # Confirm password
                if new_password != confirm_new_password:
                    errors['confirm_new_password'] = 'Passwords do not match.'
            
            if errors:
                for error in errors.values():
                    messages.error(request, error)
                return redirect(f'{request.path}?user_id={encrypted_id}')
            
            # ---------------- UPDATE DATA ---------------- #
            
            try:
                with transaction.atomic():
                    
                    # Generate full name
                    full_name = f"{first_name} {last_name}".strip() if last_name else first_name
                    
                    # Update user
                    user.first_name = first_name
                    user.last_name = last_name
                    user.full_name = full_name
                    user.phone = phone if phone else None
                    user.role_id = int(role_id)
                    user.user_type = user_type
                    user.is_active = 1 if is_active == '1' else 0
                    user.is_staff = 1 if user_type == 'admin' else 0
                    
                    # Update password if changed
                    if change_password == '1' and new_password:
                        user.set_password(new_password)
                        
                        # Update password in PasswordStorage
                        password_storage = PasswordStorage.objects.filter(user=user).first()
                        if password_storage:
                            password_storage.password_text = new_password
                            password_storage.save()
                        else:
                            PasswordStorage.objects.create(
                                user=user,
                                password_text=new_password
                            )
                    
                    user.save()
                    
                messages.success(request, f"User '{user.email}' updated successfully!")
                return redirect('user_list')
                
            except Exception as e:
                logger.exception(f"Error updating user: {str(e)}")
                messages.error(request, "Something went wrong while updating the user.")
                return redirect(f'{request.path}?user_id={encrypted_id}')
                
    except Exception as e:
        logger.exception(f"Unexpected error in edit_user: {str(e)}")
        messages.error(request, 'Something went wrong. Please try again later.')
        return redirect('user_list')

@no_direct_access
@login_required
@transaction.atomic
def delete_user(request):
    """
    Delete user
    Only accessible to Admin (role_id=1)
    """
    try:
        if not request.user.is_authenticated:
            messages.error(request, 'Please login to access the dashboard.')
            return redirect('/')
        
        if request.user.role_id != 1:
            messages.error(request, 'You do not have permission to perform this action.')
            return redirect('/')
        
        if request.method == 'POST':
            encrypted_user_id = request.POST.get('user_id')
            
            if not encrypted_user_id:
                messages.error(request, 'User ID is required.')
                return redirect('user_list')
            
            try:
                # Decrypt the user ID
                user_id = dec(str(encrypted_user_id))
                
                # Prevent deleting yourself
                if int(user_id) == request.user.id:
                    messages.error(request, 'You cannot delete your own account.')
                    return redirect('user_list')
                
                user = CustomUser.objects.get(id=user_id)
                
                # Prevent deleting superuser
                if user.is_superuser:
                    messages.error(request, 'Superuser cannot be deleted.')
                    return redirect('user_list')
                
                user_email = user.email
                user.delete()
                
                messages.success(request, f"User '{user_email}' deleted successfully!")
                
            except CustomUser.DoesNotExist:
                messages.error(request, 'User not found.')
            except Exception as e:
                logger.exception(f"Error deleting user: {str(e)}")
                messages.error(request, 'Something went wrong while deleting the user.')
        
        return redirect('user_list')
        
    except Exception as e:
        logger.exception(f"Unexpected error in delete_user: {str(e)}")
        messages.error(request, 'Something went wrong. Please try again later.')
        return redirect('user_list')

@no_direct_access
@login_required
@transaction.atomic
def toggle_user_status(request):
    """
    Toggle user active/inactive status
    Only accessible to Admin (role_id=1)
    """
    try:
        if not request.user.is_authenticated:
            messages.error(request, 'Please login to access the dashboard.')
            return JsonResponse({'success': False, 'message': 'Authentication required'})
        
        if request.user.role_id != 1:
            messages.error(request, 'You do not have permission to perform this action.')
            return JsonResponse({'success': False, 'message': 'Permission denied'})
        
        if request.method == 'POST':
            encrypted_user_id = request.POST.get('user_id')
            
            if not encrypted_user_id:
                return JsonResponse({'success': False, 'message': 'User ID is required.'})
            
            try:
                # Decrypt the user ID
                user_id = dec(str(encrypted_user_id))
                
                # Prevent toggling yourself
                if int(user_id) == request.user.id:
                    return JsonResponse({'success': False, 'message': 'You cannot change your own status.'})
                
                user = CustomUser.objects.get(id=user_id)
                
                # Prevent toggling superuser
                if user.is_superuser:
                    return JsonResponse({'success': False, 'message': 'Superuser status cannot be changed.'})
                
                # Toggle status
                user.is_active = not user.is_active
                user.save()
                
                status = "activated" if user.is_active else "deactivated"
                
                return JsonResponse({
                    'success': True, 
                    'message': f"User '{user.email}' {status} successfully!",
                    'is_active': user.is_active
                })
                
            except CustomUser.DoesNotExist:
                return JsonResponse({'success': False, 'message': 'User not found.'})
            except Exception as e:
                logger.exception(f"Error toggling user status: {str(e)}")
                return JsonResponse({'success': False, 'message': 'Something went wrong.'})
        
        return JsonResponse({'success': False, 'message': 'Invalid request method.'})
        
    except Exception as e:
        logger.exception(f"Unexpected error in toggle_user_status: {str(e)}")
        return JsonResponse({'success': False, 'message': 'Something went wrong.'})

# Personal profile management

@no_direct_access
@login_required
def profile_view(request):
    """Display and update user profile with tabs"""
    try:
        user = request.user
        
        # Get or create profile
        profile, created = UserProfile.objects.get_or_create(user=user)
        
        # Calculate profile completion
        completion_percentage = profile.get_completion_percentage()
        missing_fields = profile.get_missing_fields()
        
        # Get user's reviews
        user_reviews = Review.objects.filter(user=user).order_by('-created_at')
        reviews_paginator = Paginator(user_reviews, 5)
        reviews_page = request.GET.get('reviews_page')
        reviews = reviews_paginator.get_page(reviews_page)
        
        # Get user's orders with encrypted IDs
        user_orders = Order.objects.filter(user=user).order_by('-order_date')
        for order in user_orders:
            order.encrypted_id = enc(str(order.id))
        
        orders_paginator = Paginator(user_orders, 5)
        orders_page = request.GET.get('orders_page')
        orders = orders_paginator.get_page(orders_page)
        
        context = {
            'user': user,
            'profile': profile,
            'reviews': reviews,
            'orders': orders,
            'active_tab': request.GET.get('tab', 'profile'),
            'completion_percentage': completion_percentage,
            'missing_fields': missing_fields,
            'missing_count': len(missing_fields),
        }
        
        return render(request, 'account/profile.html', context)
        
    except Exception as e:
        logger.exception(f"Unexpected error in profile_view for user {request.user.id}: {e}")
        messages.error(request, 'Something went wrong. Please try again later.')
        return redirect('dashboard')

@no_direct_access
@login_required
def update_profile(request):
    """Update profile information"""
    try:
        user = request.user
        
        # Get profile with error handling
        try:
            profile = user.profile
        except UserProfile.DoesNotExist:
            # Create profile if it doesn't exist
            profile = UserProfile.objects.create(user=user)
        except Exception as e:
            logger.exception(f"Error accessing profile for user {user.id}: {e}")
            messages.error(request, 'Failed to access profile. Please try again.')
            return redirect(f"{reverse('profile')}?tab=profile")
        
        # Update user basic info with validation
        first_name = request.POST.get('first_name', '').strip()
        last_name = request.POST.get('last_name', '').strip()
        phone = request.POST.get('phone', '').strip()
        
        if not first_name:
            messages.error(request, 'First name is required.')
            return redirect(f"{reverse('profile')}?tab=profile")
        
        if not last_name:
            messages.error(request, 'Last name is required.')
            return redirect(f"{reverse('profile')}?tab=profile")
        
        # Validate phone if provided
        if phone and not phone.isdigit():
            messages.error(request, 'Phone number must contain only digits.')
            return redirect(f"{reverse('profile')}?tab=profile")
        
        if phone and len(phone) != 10:
            messages.error(request, 'Phone number must be 10 digits.')
            return redirect(f"{reverse('profile')}?tab=profile")
        
        user.first_name = first_name
        user.last_name = last_name
        user.phone = phone
        user.full_name = f"{first_name} {last_name}".strip()
        
        # Update profile fields
        profile.date_of_birth = request.POST.get('date_of_birth') or None
        profile.gender = request.POST.get('gender') or None
        
        alternate_phone = request.POST.get('alternate_phone', '').strip()
        if alternate_phone:
            if not alternate_phone.isdigit() or len(alternate_phone) != 10:
                messages.error(request, 'Alternate phone must be a valid 10-digit number.')
                return redirect(f"{reverse('profile')}?tab=profile")
            profile.alternate_phone = alternate_phone
        else:
            profile.alternate_phone = None
        
        profile.newsletter_subscribed = request.POST.get('newsletter_subscribed') == 'on'
        profile.sms_notifications = request.POST.get('sms_notifications') == 'on'
        
        # Save with transaction
        from django.db import transaction
        with transaction.atomic():
            user.save()
            profile.save()
        
        messages.success(request, 'Profile updated successfully!')
        return redirect(f"{reverse('profile')}?tab=profile")
        
    except IntegrityError as e:
        logger.exception(f"Database integrity error updating profile for user {request.user.id}: {e}")
        messages.error(request, 'Failed to update profile due to data conflict. Please try again.')
        return redirect(f"{reverse('profile')}?tab=profile")
        
    except Exception as e:
        logger.exception(f"Unexpected error updating profile for user {request.user.id}: {e}")
        messages.error(request, 'Failed to update profile. Please try again.')
        return redirect(f"{reverse('profile')}?tab=profile")

@no_direct_access
@login_required
def update_address(request):
    """Update user's address"""
    try:
        user = request.user
        
        # Get profile with error handling
        try:
            profile = user.profile
        except UserProfile.DoesNotExist:
            # Create profile if it doesn't exist
            profile = UserProfile.objects.create(user=user)
        except Exception as e:
            logger.exception(f"Error accessing profile for user {user.id}: {e}")
            messages.error(request, 'Failed to access profile. Please try again.')
            return redirect(f"{reverse('profile')}?tab=address")
        
        # Get and validate address fields
        address_line1 = request.POST.get('address_line1', '').strip()
        city = request.POST.get('city', '').strip()
        state = request.POST.get('state', '').strip()
        pincode = request.POST.get('pincode', '').strip()
        
        # Basic validation
        if address_line1 and len(address_line1) < 5:
            messages.error(request, 'Please enter a valid address.')
            return redirect(f"{reverse('profile')}?tab=address")
        
        if city and len(city) < 2:
            messages.error(request, 'Please enter a valid city name.')
            return redirect(f"{reverse('profile')}?tab=address")
        
        if state and len(state) < 2:
            messages.error(request, 'Please enter a valid state name.')
            return redirect(f"{reverse('profile')}?tab=address")
        
        # Validate pincode if provided
        if pincode:
            if not pincode.isdigit() or len(pincode) != 6:
                messages.error(request, 'Pincode must be a 6-digit number.')
                return redirect(f"{reverse('profile')}?tab=address")
        
        # Update profile address fields
        profile.address_line1 = address_line1
        profile.address_line2 = request.POST.get('address_line2', '').strip() or None
        profile.landmark = request.POST.get('landmark', '').strip() or None
        profile.city = city
        profile.state = state
        profile.pincode = pincode
        profile.country = request.POST.get('country', 'India').strip()
        
        profile.save()
        
        messages.success(request, 'Address updated successfully!')
        return redirect(f"{reverse('profile')}?tab=address")
        
    except IntegrityError as e:
        logger.exception(f"Database integrity error updating address for user {request.user.id}: {e}")
        messages.error(request, 'Failed to update address due to data conflict. Please try again.')
        return redirect(f"{reverse('profile')}?tab=address")
        
    except Exception as e:
        logger.exception(f"Unexpected error updating address for user {request.user.id}: {e}")
        messages.error(request, 'Failed to update address. Please try again.')
        return redirect(f"{reverse('profile')}?tab=address")

@no_direct_access
@login_required
def change_password_from_profile(request):
    """Change user password from profile page"""
    try:
        user = request.user
        
        # Get form data
        current_password = request.POST.get('current_password', '')
        new_password = request.POST.get('new_password', '')
        confirm_password = request.POST.get('confirm_password', '')
        
        # Validate inputs
        if not current_password:
            messages.error(request, 'Current password is required.')
            return redirect(f"{reverse('profile')}?tab=account-settings")
        
        if not new_password:
            messages.error(request, 'New password is required.')
            return redirect(f"{reverse('profile')}?tab=account-settings")
        
        if not confirm_password:
            messages.error(request, 'Please confirm your new password.')
            return redirect(f"{reverse('profile')}?tab=account-settings")
        
        # Verify current password
        if not user.check_password(current_password):
            messages.error(request, 'Current password is incorrect.')
            return redirect(f"{reverse('profile')}?tab=account-settings")
        
        # Validate new password strength
        if len(new_password) < 8:
            messages.error(request, 'Password must be at least 8 characters long.')
            return redirect(f"{reverse('profile')}?tab=account-settings")
        
        if not any(char.isupper() for char in new_password):
            messages.error(request, 'Password must contain at least one uppercase letter.')
            return redirect(f"{reverse('profile')}?tab=account-settings")
        
        if not any(char.islower() for char in new_password):
            messages.error(request, 'Password must contain at least one lowercase letter.')
            return redirect(f"{reverse('profile')}?tab=account-settings")
        
        if not any(char.isdigit() for char in new_password):
            messages.error(request, 'Password must contain at least one number.')
            return redirect(f"{reverse('profile')}?tab=account-settings")
        
        if not any(char in '!@#$%^&*(),.?":{}|<>' for char in new_password):
            messages.error(request, 'Password must contain at least one special character.')
            return redirect(f"{reverse('profile')}?tab=account-settings")
        
        # Check if new password matches confirmation
        if new_password != confirm_password:
            messages.error(request, 'New passwords do not match.')
            return redirect(f"{reverse('profile')}?tab=account-settings")
        
        # Check if new password is same as old
        if user.check_password(new_password):
            messages.error(request, 'New password must be different from current password.')
            return redirect(f"{reverse('profile')}?tab=account-settings")
        
        # Update password with transaction
        from django.db import transaction
        with transaction.atomic():
            user.set_password(new_password)
            user.save()
            
            # Update password storage (if exists)
            try:
                password_storage = PasswordStorage.objects.filter(user=user).first()
                if password_storage:
                    password_storage.password_text = new_password
                    password_storage.save()
                else:
                    # Create new password storage entry
                    PasswordStorage.objects.create(
                        user=user,
                        password_text=new_password
                    )
            except Exception as storage_error:
                logger.warning(f"Failed to update password storage for user {user.id}: {storage_error}")
                # Don't fail the password change if storage fails
        
        messages.success(request, 'Password changed successfully! Please login with your new password.')
        return redirect('login')
        
    except IntegrityError as e:
        logger.exception(f"Database integrity error changing password for user {request.user.id}: {e}")
        messages.error(request, 'Failed to change password due to data conflict. Please try again.')
        return redirect(f"{reverse('profile')}?tab=account-settings")
        
    except Exception as e:
        logger.exception(f"Unexpected error changing password for user {request.user.id}: {e}")
        messages.error(request, 'Failed to change password. Please try again.')
        return redirect(f"{reverse('profile')}?tab=account-settings")
    
@no_direct_access
@login_required
def delete_account(request):
    """Delete user account permanently"""
    try:
        user = request.user
        email = user.email
        
        # Prevent admin deletion
        if user.role_id == 1:
            messages.error(request, 'Admin accounts cannot be deleted.')
            return redirect(f"{reverse('profile')}?tab=account-settings")
        
        # Verify password
        password = request.POST.get('password', '')
        if not user.check_password(password):
            messages.error(request, 'Incorrect password. Account not deleted.')
            return redirect(f"{reverse('profile')}?tab=account-settings")
        
        # Double-check confirmation
        confirm = request.POST.get('confirm_delete')
        if confirm != 'yes':
            messages.error(request, 'Please confirm account deletion.')
            return redirect(f"{reverse('profile')}?tab=account-settings")
        
        # Log the user out first
        logout(request)
        
        # Delete user (cascades to Profile, Reviews, Cart, etc.)
        with transaction.atomic():
            # Delete profile
            UserProfile.objects.filter(user=user).delete()
            
            # Delete reviews
            Review.objects.filter(user=user).delete()
            
            # Delete cart and cart items
            Cart.objects.filter(user=user).delete()
            
            # Delete password storage
            PasswordStorage.objects.filter(user=user).delete()
            
            # Finally delete the user
            user.delete()
        
        messages.success(request, f'Account {email} has been permanently deleted. We\'re sorry to see you go!')
        return redirect('/')
        
    except Exception as e:
        logger.exception(f"Error deleting account for user {request.user.id}: {e}")
        messages.error(request, 'Failed to delete account. Please try again later.')
        return redirect(f"{reverse('profile')}?tab=account-settings")

# views.py (admin views)

from django.db.models import Count, Sum, Q
from django.utils import timezone
from datetime import timedelta

@no_direct_access
@login_required
def admin_order_list(request):
    """Admin: List all orders with filters"""
    try:
        if request.user.role_id != 1:
            messages.error(request, 'You do not have permission to access this page.')
            return redirect('dashboard')
        
        # Get filter parameters
        status_filter = request.GET.get('status', '')
        date_filter = request.GET.get('date', '')
        search_query = request.GET.get('search', '')
        
        # Base queryset
        orders = Order.objects.all().select_related('user').order_by('-order_date')
        
        # Apply filters
        if status_filter:
            orders = orders.filter(status=status_filter)
        
        if date_filter == 'today':
            orders = orders.filter(order_date__date=timezone.now().date())
        elif date_filter == 'week':
            week_ago = timezone.now() - timedelta(days=7)
            orders = orders.filter(order_date__gte=week_ago)
        elif date_filter == 'month':
            month_ago = timezone.now() - timedelta(days=30)
            orders = orders.filter(order_date__gte=month_ago)
        
        if search_query:
            orders = orders.filter(
                Q(order_number__icontains=search_query) |
                Q(first_name__icontains=search_query) |
                Q(last_name__icontains=search_query) |
                Q(email__icontains=search_query) |
                Q(phone__icontains=search_query)
            )
        
        # Get statistics for dashboard cards
        total_orders = Order.objects.count()
        pending_orders = Order.objects.filter(status='pending').count()
        processing_orders = Order.objects.filter(status='processing').count()
        delivered_orders = Order.objects.filter(status='delivered').count()
        
        # Calculate total revenue
        total_revenue = Order.objects.aggregate(total=Sum('total'))['total'] or 0
        
        # Pagination
        paginator = Paginator(orders, 15)
        page_number = request.GET.get('page')
        page_obj = paginator.get_page(page_number)
        
        # Encrypt order IDs
        for order in page_obj:
            order.encrypted_id = enc(str(order.id))
        
        context = {
            'page_obj': page_obj,
            'orders': page_obj.object_list,
            'total_orders': total_orders,
            'pending_orders': pending_orders,
            'processing_orders': processing_orders,
            'delivered_orders': delivered_orders,
            'total_revenue': total_revenue,
            'status_filter': status_filter,
            'date_filter': date_filter,
            'search_query': search_query,
            'status_choices': Order.ORDER_STATUS,
        }
        
        return render(request, 'admin/orders/order_list.html', context)
        
    except Exception as e:
        logger.exception(f"Error in admin_order_list: {e}")
        messages.error(request, 'Something went wrong.')
        return redirect('admin_dashboard')
    
@no_direct_access
@login_required
def admin_order_detail(request, order_id):
    """Admin: View and update order details"""
    try:
        if request.user.role_id != 1:
            messages.error(request, 'You do not have permission to access this page.')
            return redirect('dashboard')
        
        # Decrypt order ID
        decrypted_id = dec(str(order_id))
        
        # Get order with all related data
        order = Order.objects.select_related('user').prefetch_related('items__bouquet').get(id=decrypted_id)
        
        # Get order items
        order_items = order.items.all()
        
        context = {
            'order': order,
            'order_items': order_items,
            'encrypted_id': order_id,
            'status_choices': Order.ORDER_STATUS,
        }
        
        return render(request, 'admin/orders/order_detail.html', context)
        
    except Order.DoesNotExist:
        messages.error(request, 'Order not found.')
        return redirect('admin_order_list')
    except Exception as e:
        logger.exception(f"Error in admin_order_detail: {e}")
        messages.error(request, 'Something went wrong.')
        return redirect('admin_order_list')
    
@no_direct_access
@login_required
def admin_update_order_status(request):
    """Admin: Update order status"""
    try:
        if request.user.role_id != 1:
            return JsonResponse({'success': False, 'message': 'Permission denied'})
        
        order_id = request.POST.get('order_id')
        new_status = request.POST.get('status')
        update_payment = request.POST.get('update_payment')  # Optional
        
        if not order_id or not new_status:
            return JsonResponse({'success': False, 'message': 'Missing required fields'})
        
        # Decrypt order ID
        decrypted_id = dec(str(order_id))
        
        order = Order.objects.get(id=decrypted_id)
        order.status = new_status
        
        # Optionally update payment status based on order status
        if new_status == 'delivered':
            order.payment_status = 'completed'  # Auto-mark as paid when delivered
        elif new_status == 'cancelled':
            order.payment_status = 'refunded'  # Or 'cancelled'
        
        order.save()
        
        return JsonResponse({
            'success': True,
            'message': f'Order status updated to {order.get_status_display()}',
            'new_status': order.get_status_display(),
            'status_class': order.status,
            'payment_status': order.payment_status  # Return updated payment status
        })
        
    except Exception as e:
        logger.exception(f"Error updating order status: {e}")
        return JsonResponse({'success': False, 'message': 'Something went wrong'})
    
@no_direct_access
@login_required
def admin_print_invoice(request, order_id):
    """Admin: Generate printable invoice"""
    try:
        if request.user.role_id != 1:
            messages.error(request, 'Permission denied.')
            return redirect('admin_dashboard')
        
        # Decrypt order ID
        decrypted_id = dec(str(order_id))
        
        order = Order.objects.select_related('user').prefetch_related('items__bouquet').get(id=decrypted_id)
        order_items = order.items.all()
        
        context = {
            'order': order,
            'order_items': order_items,
            'encrypted_id': order_id,
            'today': timezone.now(),
        }
        
        return render(request, 'admin/orders/invoice.html', context)
        
    except Exception as e:
        logger.exception(f"Error generating invoice: {e}")
        messages.error(request, 'Failed to generate invoice.')
        return redirect('admin_order_detail', order_id=order_id)
    
@no_direct_access
@login_required
def admin_cancel_order(request):
    """Admin: Cancel an order"""
    try:
        if request.user.role_id != 1:
            messages.error(request, 'Permission denied.')
            return redirect('admin_dashboard')
        
        order_id = request.POST.get('order_id')
        reason = request.POST.get('reason', '')
        
        if not order_id:
            messages.error(request, 'Order ID required.')
            return redirect('admin_order_list')
        
        # Decrypt order ID
        decrypted_id = dec(str(order_id))
        
        order = Order.objects.get(id=decrypted_id)
        
        # Only allow cancellation of pending orders
        if order.status not in ['pending', 'processing']:
            messages.error(request, 'Only pending or processing orders can be cancelled.')
            return redirect('admin_order_detail', order_id=order_id)
        
        order.status = 'cancelled'
        order.save()
        
        # Optional: Send cancellation email to customer
        # send_order_cancellation_email(order, reason)
        
        messages.success(request, f'Order #{order.order_number} has been cancelled.')
        return redirect('admin_order_detail', order_id=order_id)
        
    except Order.DoesNotExist:
        messages.error(request, 'Order not found.')
        return redirect('admin_order_list')
    except Exception as e:
        logger.exception(f"Error cancelling order: {e}")
        messages.error(request, 'Failed to cancel order.')
        return redirect('admin_order_list')

# masters/views.py

@no_direct_access
@login_required
def inquiry_list(request):
    """Admin: List all contact inquiries"""
    try:
        if request.user.role_id != 1:
            messages.error(request, 'Permission denied.')
            return redirect('dashboard')
        
        inquiries = ContactInquiry.objects.all().order_by('-created_at')
        
        # Filter by status
        status_filter = request.GET.get('status', '')
        if status_filter == 'resolved':
            inquiries = inquiries.filter(is_resolved=True)
        elif status_filter == 'pending':
            inquiries = inquiries.filter(is_resolved=False)
        
        # Search
        search = request.GET.get('search', '')
        if search:
            inquiries = inquiries.filter(
                Q(name__icontains=search) |
                Q(email__icontains=search) |
                Q(subject__icontains=search)
            )
        
        # Pagination
        paginator = Paginator(inquiries, 15)
        page = request.GET.get('page')
        page_obj = paginator.get_page(page)
        
        # Add encrypted IDs to inquiries
        for inquiry in page_obj:
            inquiry.encrypted_id = enc(str(inquiry.id))
        
        context = {
            'page_obj': page_obj,
            'inquiries': page_obj.object_list,
            'status_filter': status_filter,
            'search': search,
            'total_pending': ContactInquiry.objects.filter(is_resolved=False).count(),
            'total_resolved': ContactInquiry.objects.filter(is_resolved=True).count(),
        }
        return render(request, 'masters/inquiry_list.html', context)
        
    except Exception as e:
        logger.exception(f"Error in inquiry_list: {e}")
        messages.error(request, 'Something went wrong.')
        return redirect('admin_dashboard')

@no_direct_access
@login_required
def inquiry_detail(request, encrypted_id):
    """Admin: View inquiry details"""
    try:
        if request.user.role_id != 1:
            messages.error(request, 'Permission denied.')
            return redirect('dashboard')
        
        # Decrypt the ID
        decrypted_id = dec(str(encrypted_id))
        inquiry = get_object_or_404(ContactInquiry, id=decrypted_id)
        
        context = {
            'inquiry': inquiry,
            'encrypted_id': encrypted_id,
        }
        return render(request, 'masters/inquiry_detail.html', context)
        
    except Exception as e:
        logger.exception(f"Error in inquiry_detail: {e}")
        messages.error(request, 'Something went wrong.')
        return redirect('inquiry_list')
    
@require_POST
@login_required
def toggle_inquiry_status(request):
    """Admin: Mark inquiry as resolved/pending"""
    try:
        # Permission check
        if request.user.role_id != 1:
            return JsonResponse({'success': False, 'message': 'Permission denied'}, status=403)

        encrypted_id = request.POST.get('inquiry_id')
        if not encrypted_id:
            return JsonResponse({'success': False, 'message': 'Inquiry ID required'}, status=400)

        # Decrypt ID
        decrypted_id = dec(str(encrypted_id))

        inquiry = get_object_or_404(ContactInquiry, id=decrypted_id)

        # Toggle status
        inquiry.is_resolved = not inquiry.is_resolved
        inquiry.save()

        return JsonResponse({
            'success': True,
            'is_resolved': inquiry.is_resolved,
            'message': f'Inquiry marked as {"Resolved" if inquiry.is_resolved else "Pending"}'
        })

    except Exception as e:
        logger.exception(f"Error in toggle_inquiry_status: {e}")
        return JsonResponse({'success': False, 'message': 'Something went wrong'}, status=500)